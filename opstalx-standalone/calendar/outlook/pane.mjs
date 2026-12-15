import {hasGuestLink, plannerUrl, validLink} from './meeting.mjs'

const office = globalThis.Office
const button = document.getElementById('schedule')
const status = document.getElementById('status')
const talx = 'https://talx.opslinx.de'

function invoke(call) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Outlook hat auf die Anfrage nicht geantwortet.')), 12000)
    call(result => {
      clearTimeout(timer)
      if (result.status === office.AsyncResultStatus.Succeeded) resolve(result.value)
      else reject(new Error(result.error?.message || 'Outlook konnte den Termin nicht bearbeiten.'))
    })
  })
}

async function times(item) {
  const dates = await Promise.all([item.start, item.end].map(time => invoke(done => time.getAsync(done))))
  const [start, end] = dates.map(date => Math.floor(date.getTime() / 1000))
  if (end - start > 12 * 3600) throw new Error('Wählen Sie einen Termin mit Uhrzeit und höchstens zwölf Stunden Dauer.')
  return [start, end]
}

function webPlanner(popup, url, state) {
  return new Promise((resolve, reject) => {
    function finish(error, link) {
      clearInterval(watch)
      clearTimeout(timer)
      window.removeEventListener('message', receive)
      if (error) reject(new Error(error))
      else resolve(link)
    }
    function receive(event) {
      const {data} = event
      if (event.source === popup && event.origin === location.origin &&
          data?.type === 'opstalx-calendar-result' && data.state === state && validLink(data.url, talx)) {
        finish(null, data.url)
      }
    }
    const watch = setInterval(() => {
      if (popup.closed) finish('Konferenzplanung abgebrochen.')
    }, 500)
    const timer = setTimeout(() => finish('Die Konferenzplanung hat zu lange gedauert.'), 180000)
    window.addEventListener('message', receive)
    popup.location.replace(url.href)
  })
}

async function addConference(item, popup) {
  if (hasGuestLink(await invoke(done => item.body.getAsync(office.CoercionType.Text, done)), talx)) {
    throw new Error('Der Termin enthält bereits einen OpsTalX-Beitrittslink.')
  }
  const [start, end] = await times(item)
  const {url, state} = plannerUrl(location.origin, popup ? 'outlook-web' : 'outlook', start, end)
  let link
  if (popup) link = await webPlanner(popup, url, state)
  else {
    const dialog = await invoke(done => office.context.ui.displayDialogAsync(url.href, {height:55, width:45}, done))
    link = await new Promise((resolve, reject) => {
      dialog.addEventHandler(office.EventType.DialogEventReceived, () => reject(new Error('Konferenzplanung abgebrochen.')))
      dialog.addEventHandler(office.EventType.DialogMessageReceived, event => {
        if (event.origin && event.origin !== location.origin) return
        let data
        try { data = JSON.parse(event.message) } catch { return }
        if (data.type !== 'opstalx-calendar-result' || data.state !== state || !validLink(data.url, talx)) return
        resolve(data.url)
      })
    }).finally(() => dialog.close())
  }
  const fresh = await times(item)
  if (fresh[0] !== start || fresh[1] !== end) throw new Error('Die Terminzeit hat sich geändert. Bitte erneut planen.')
  const type = await invoke(done => item.body.getTypeAsync(done))
  const body = await invoke(done => item.body.getAsync(type, done))
  if (hasGuestLink(body, talx)) throw new Error('Der Termin enthält bereits einen OpsTalX-Beitrittslink.')
  const text = type === office.CoercionType.Html ? `<p><a href="${link}">OpsTalX-Konferenz beitreten</a></p>` :
    `OpsTalX-Konferenz beitreten\r\n${link}\r\n\r\n`
  await invoke(done => item.body.prependAsync(text, {coercionType:type}, done))
}

office.onReady(() => {
  const item = office.context.mailbox.item
  if (!item?.start?.getAsync || !item?.body?.prependAsync) {
    status.textContent = 'Öffnen Sie einen Termin zur Bearbeitung.'
    return
  }
  button.disabled = false
  button.onclick = async () => {
    button.disabled = true
    status.textContent = 'OpsTalX-Konferenz wird vorbereitet …'
    let popup
    try {
      if (office.context.platform === 'OfficeOnline') {
        popup = window.open('about:blank', '_blank', 'popup,width=560,height=520')
        if (!popup) throw new Error('Das Konferenzfenster konnte nicht geöffnet werden.')
      }
      await addConference(item, popup)
      status.textContent = 'Der Beitrittslink steht im Termin.'
    } catch (error) {
      status.textContent = error.message
    } finally {
      popup?.close()
      button.disabled = false
    }
  }
})
