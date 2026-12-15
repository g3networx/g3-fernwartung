/* global ExtensionAPI, ExtensionCommon, Services, Cu */
const editorUrl = 'chrome://calendar/content/calendar-item-iframe.xhtml'
const {ExtensionSupport} = ChromeUtils.importESModule('resource:///modules/ExtensionSupport.sys.mjs')
const talxOrigin = 'https://talx.opslinx.de'
const joinPattern = /\/__opstalx_app__\/index\.html#calendar=\d{10}\.[A-Za-z0-9_-]{43}/

function eventTimes(win) {
  const editor = win.wrappedJSObject || win
  const {gStartTime:start, gEndTime:end} = editor
  if (!start || !end || start.isDate || end.isDate || end.nativeTime <= start.nativeTime) return null
  return [Math.floor(start.nativeTime / 1000000), Math.floor(end.nativeTime / 1000000)]
}

function description(doc) {
  return doc.getElementById('item-description')
}

function hasLink(doc) {
  const content = description(doc)?.contentDocument?.body
  return joinPattern.test(content?.innerHTML || '')
}

this.opstalxCalendar = class extends ExtensionAPI {
  getAPI(context) {
    const controls = new Map()
    const pending = new Map()
    const windows = new Set()
    const listenerId = 'opstalx-calendar-event-editor'
    let subscriber

    function attach(doc) {
      if (doc.documentURI !== editorUrl || controls.has(doc)) return
      const field = description(doc)
      if (!field) return
      const win = doc.defaultView
      const state = win.wrappedJSObject || win
      if (!state.calendarItem?.startDate && !state.gStartTime) return
      const container = doc.createXULElement('hbox')
      container.setAttribute('align', 'center')
      const button = doc.createXULElement('button')
      button.id = 'opstalx-calendar-schedule'
      button.setAttribute('label', 'OpsTalX-Konferenz hinzufügen')
      const status = doc.createXULElement('label')
      status.id = 'opstalx-calendar-status'
      status.setAttribute('role', 'status')
      container.append(button, status)
      field.before(container)
      controls.set(doc, container)
      let active
      win.addEventListener('unload', () => {
        controls.delete(doc)
        if (active) pending.delete(active)
      }, {once:true})

      button.addEventListener('command', () => {
        const times = eventTimes(win)
        if (!times || hasLink(doc) || !subscriber) {
          status.value = !times ? 'Wählen Sie einen Termin mit Uhrzeit.' : hasLink(doc) ?
            'Der Beitrittslink steht bereits im Termin.' : 'OpsTalX ist noch nicht bereit.'
          return
        }
        active = Services.uuid.generateUUID().toString()
        pending.set(active, {doc, win, button, status, times})
        button.disabled = true
        status.value = 'OpsTalX-Konferenz wird vorbereitet …'
        subscriber.async(active, ...times).catch(Cu.reportError)
      })
    }

    const loadFrame = event => {
      const doc = event.target.nodeType === 9 ? event.target : event.target.contentDocument
      if (doc) attach(doc)
    }
    ExtensionSupport.registerWindowListener(listenerId, {
      chromeURLs:['chrome://messenger/content/messenger.xhtml', 'chrome://calendar/content/calendar-event-dialog.xhtml'],
      onLoadWindow(win) {
        win.addEventListener('load', loadFrame, true)
        windows.add(win)
        for (const frame of win.document.querySelectorAll('iframe')) {
          if (frame.contentDocument) attach(frame.contentDocument)
        }
      },
      onUnloadWindow(win) {
        win.removeEventListener('load', loadFrame, true)
        windows.delete(win)
      },
    })
    context.callOnClose({close() {
      ExtensionSupport.unregisterWindowListener(listenerId)
      for (const window of windows) window.removeEventListener('load', loadFrame, true)
      windows.clear()
      for (const control of controls.values()) control.remove()
      controls.clear()
      pending.clear()
    }})

    return {opstalxCalendar:{
      onSchedule:new ExtensionCommon.EventManager({context, name:'opstalxCalendar.onSchedule', register(fire) {
        subscriber = fire
        return () => { subscriber = undefined }
      }}).api(),
      async finish(id, link, error) {
        const request = pending.get(id)
        if (!request) return
        pending.delete(id)
        const {doc, win, button, status, times} = request
        button.disabled = false
        if (error) { status.value = error; return }
        try {
          const current = eventTimes(win)
          if (!current || current[0] !== times[0] || current[1] !== times[1]) {
            throw new Error('Die Terminzeit hat sich geändert. Bitte erneut planen.')
          }
          if (hasLink(doc)) throw new Error('Der Beitrittslink steht bereits im Termin.')
          const url = Services.io.newURI(link)
          if (url.prePath !== talxOrigin || !/^\/__opstalx_app__\/index\.html#calendar=\d{10}\.[A-Za-z0-9_-]{43}$/.test(url.pathQueryRef)) {
            throw new Error('Der Beitrittslink ist ungültig.')
          }
          const field = description(doc)
          const editor = field.getHTMLEditor(field.contentWindow)
          editor.endOfDocument()
          editor.insertHTML(`<p><a href="${url.spec}">OpsTalX-Konferenz beitreten</a></p>`)
          status.value = 'Der Beitrittslink steht im Termin.'
        } catch (failure) { status.value = failure.message }
      },
    }}
  }
}
