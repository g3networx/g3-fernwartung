"""Calendar lab checks with an Office.js adapter and the real room allocator."""

from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time

from playwright.sync_api import sync_playwright

from lab import fixture


OFFICE = r"""
const done = (callback, value) => callback({status:'succeeded', value});
const date = (offset, callback) => done(callback, new Date(window.opstalxClock + offset));
const pane = {
  DialogEventReceived:'close', DialogMessageReceived:'message'
};
window.opstalxClock = Date.now();
window.draft = '<p>Vorhandene Terminbeschreibung.</p>';
window.Office = {
  onReady: callback => callback(), AsyncResultStatus:{Succeeded:'succeeded'},
  CoercionType:{Html:'html',Text:'text'}, EventType:pane,
  context:{
    mailbox:{item:{start:{getAsync:cb=>date(0,cb)},end:{getAsync:cb=>date(3600000,cb)},
      body:{getAsync:(_,cb)=>done(cb,window.draft),getTypeAsync:cb=>done(cb,'html'),
        prependAsync:(text,_,cb)=>{window.draft=text+window.draft;done(cb);}}}},
    ui:{
      displayDialogAsync(url,_,callback) {
        const dialog=window.open(url);
        let listener;
        done(callback, {addEventHandler(name,handler) {
          if (name==='message') {
            listener=event=>{if (event.source===dialog) handler({origin:event.origin,message:event.data});};
            addEventListener('message',listener);
          }
        }, close() {removeEventListener('message',listener);dialog.close();}});
      },
      messageParent(message, options) {window.opener.postMessage(message, options.targetOrigin);}
    }
  }
};
"""


def outlook_and_rooms():
    with TemporaryDirectory() as output, fixture(Path(output)) as (origin, rooms, counts), sync_playwright() as driver:
        browser = driver.chromium.launch(channel='msedge', headless=True, args=['--mute-audio'])
        context = browser.new_context()
        context.route('https://appsforoffice.microsoft.com/**', lambda route: route.fulfill(
            content_type='application/javascript', body=OFFICE))
        page = context.new_page()
        page.on('pageerror', lambda error: print(error, flush=True))
        page.goto(origin+'/lab/sign-in/organizer')
        page.goto(origin+'/calendar-addin/pane.html')
        with page.expect_popup() as spawned:
            page.locator('#schedule').click()
        planner = spawned.value
        planner.locator('button[type=submit]').click()
        page.wait_for_function("document.querySelector('#status').textContent.includes('steht im Termin')")
        body = page.evaluate('window.draft')
        code = re.search(r'#calendar=(\d{10})\.[\w-]{43}', body)[1]
        assert body.count('#calendar=') == 1 and 'Vorhandene Terminbeschreibung.' in body
        room = rooms.find(code)
        assert room and counts['opstalx_calendar_reserve'] == 1
        page.locator('#schedule').click()
        page.wait_for_function("document.querySelector('#status').textContent.includes('bereits')")
        assert counts['opstalx_calendar_reserve'] == 1

        params = dict(mode='moderate', state='b'*32, code=code)
        moderator_path = origin+'/opstalx/calendar/planner?'+'&'.join(f'{k}={v}' for k,v in params.items())
        page.goto(moderator_path)
        csrf = page.locator('input[name=csrf]').input_value()
        form = dict(csrf=csrf, customer='1', code=code, action='moderate')
        response = context.request.post(origin+'/opstalx/calendar/submit', multipart=form)
        assert response.ok and response.json()['room'] == room
        assert context.request.post(origin+'/opstalx/calendar/submit', multipart={**form,'csrf':'wrong'}).status == 403
        context.request.get(origin+'/lab/sign-in/other')
        assert context.request.post(origin+'/opstalx/calendar/submit', multipart=form).status == 404
        context.request.get(origin+'/lab/sign-in/denied')
        assert context.request.get(moderator_path).status == 403

        now = int(time.time())
        future = rooms.reserve('organizer', 1, 'a'*32, now+86400, now+87000)
        assert rooms.find(future) is None
        assert rooms.reserve('organizer', 1, 'a'*32, now+86400, now+87000) == future
        assert rooms.reserve('organizer', 1, 'a'*32, now+86400, now+87500) is False
        assert rooms.calendar_moderator(future, 'organizer', 1) is None
        browser.close()
    print('Outlook appointment adapter: draft preserved, one link inserted, repeat blocked. Calendar ACL, CSRF, scheduling window and idempotency passed.')


if __name__ == '__main__':
    outlook_and_rooms()
