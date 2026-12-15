const {mode, state, talx} = document.documentElement.dataset
const params = new URLSearchParams(location.search)
const form = document.querySelector('form')
const output = document.getElementById('status')
const button = form.querySelector('button')
const requestId = params.get('request_id')
const start = Number(params.get('start'))
const end = Number(params.get('end'))
const scheduled = mode !== 'moderate'
const bytes = crypto.getRandomValues(new Uint8Array(32))
const secret = btoa(String.fromCharCode(...bytes)).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '')
let complete = false

if (scheduled && Number.isSafeInteger(start) && Number.isSafeInteger(end) && end > start) {
  const date = new Intl.DateTimeFormat('de-DE', {dateStyle:'medium', timeStyle:'short'})
  document.getElementById('time').textContent = `${date.format(start * 1000)} – ${date.format(end * 1000)}`
}

function send(result) {
  const message = {type:'opstalx-calendar-result', state, ...result}
  if (mode === 'outlook') {
    globalThis.Office.context.ui.messageParent(JSON.stringify(message), {targetOrigin:location.origin})
  } else if (mode === 'outlook-web') {
    window.opener.postMessage(message, location.origin)
  } else if (mode === 'moderate') {
    window.opener.postMessage(message, talx)
  } else {
    window.postMessage(message, location.origin)
  }
}

form.addEventListener('submit', async event => {
  event.preventDefault()
  if (button.disabled || complete) return
  button.disabled = true
  output.textContent = 'OpsTalX verarbeitet die Anfrage …'
  try {
    const data = new FormData(form)
    data.set('action', scheduled ? 'reserve' : 'moderate')
    if (scheduled) {
      data.set('start', String(start))
      data.set('end', String(end))
      data.set('request_id', requestId || '')
    } else data.set('code', params.get('code') || '')
    const response = await fetch(form.action, {method:'POST', body:data, redirect:'error', cache:'no-store'})
    if (!response.ok) throw new Error(response.status === 404 ? 'Der Raum ist noch nicht verfügbar oder gehört einem anderen Organisator.' : 'OpsTalX konnte die Konferenz nicht anlegen. Prüfen Sie den Termin und Ihre Anmeldung.')
    const result = await response.json()
    if (scheduled) {
      if (!/^\d{10}$/.test(result.code || '')) throw new Error('Ungültige Serverantwort.')
      send({url:`${talx}/__opstalx_app__/index.html#calendar=${result.code}.${secret}`})
    } else send({room:result.room, jwt:result.jwt})
    complete = true
    output.textContent = scheduled ? 'Konferenz angelegt.' : 'Freigabe erteilt.'
  } catch (error) {
    output.textContent = error.message || 'Die Anfrage ist fehlgeschlagen.'
    button.disabled = false
  }
})
