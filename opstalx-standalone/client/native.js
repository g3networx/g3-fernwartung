const pending = new Map()
let sequence = 0
let portalReceiver
let contactReceiver
let conferenceReceiver

function receive(data) {
  if (data.kind === 'grant') {
    portalReceiver?.(data.url)
    return
  }
  if (data.kind === 'contact') {
    contactReceiver?.(data.id)
    return
  }
  if (data.kind === 'conferenceTarget') {
    conferenceReceiver?.(data.id, data.grant)
    return
  }
  pending.get(data.request)?.(data)
}

globalThis.opstalxReceive = receive
globalThis.chrome?.webview?.addEventListener('message', event => receive(event.data))

export function host(kind, payload = {}) {
  const request = ++sequence
  const message = {kind, request, ...payload}
  if (globalThis.chrome?.webview) chrome.webview.postMessage(message)
  else if (globalThis.OpsTalxNative) OpsTalxNative.postMessage(JSON.stringify(message))
  else return Promise.reject(new Error('OpsTalX-Berechtigungsdienst fehlt.'))
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      pending.delete(request)
      reject(new Error('Zeitüberschreitung.'))
    }, kind === 'installUpdate' ? 180000 : 12000)
    pending.set(request, data => {
      clearTimeout(timer)
      pending.delete(request)
      if (data.failed) {
        const error = new Error('Der Server ist zurzeit nicht erreichbar.')
        error.code = data.code
        reject(error)
      }
      else resolve(data)
    })
  })
}

export function onPortalGrant(receiver) {
  portalReceiver = receiver
}

export function onDirectoryContact(receiver) {
  contactReceiver = receiver
}

export function onConferenceTarget(receiver) {
  conferenceReceiver = receiver
}
