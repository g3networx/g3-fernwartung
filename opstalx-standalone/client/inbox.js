import {bytes, encode} from './crypto.js'
import {host} from './native.js'
import {getPublicKeyAsync, signAsync} from './vendor/ed25519.js'
import {createInviteKey, openInvitation} from './secure-invite.js'

const talx = 'https://talx.opslinx.de'
const registry = 'wss://linx.g3nx.net/ws/register'
const domain = bytes('opslinx-device-registration-v1\0')
const wait = delay => new Promise(resolve => setTimeout(resolve, delay))
const concat = (...parts) => Uint8Array.from(parts.flatMap(part => [...part]))

function varint(value) {
  const result = []
  while (value > 127) {
    result.push((value & 127) | 128)
    value >>>= 7
  }
  return [...result, value]
}

function field(index, value) {
  return concat(varint(index * 8 + 2), varint(value.length), value)
}

function database() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('opstalx-device', 1)
    request.onupgradeneeded = () => request.result.createObjectStore('keys')
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

async function identity() {
  const store = await database()
  try {
    const previous = await new Promise((resolve, reject) => {
      const request = store.transaction('keys').objectStore('keys').get('main')
      request.onsuccess = () => resolve(request.result)
      request.onerror = () => reject(request.error)
    })
    if (previous) return previous
    const random = crypto.getRandomValues(new Uint32Array(1))[0]
    const device = {
      id:String(1000000000 + random % 1000000000),
      uuid:crypto.getRandomValues(new Uint8Array(16)),
    }
    try {
      const pair = await crypto.subtle.generateKey('Ed25519', false, ['sign', 'verify'])
      device.key = pair.privateKey
      device.publicKey = new Uint8Array(await crypto.subtle.exportKey('raw', pair.publicKey))
    } catch (error) {
      if (error.name !== 'NotSupportedError') throw error
      device.seed = crypto.getRandomValues(new Uint8Array(32))
      device.publicKey = await getPublicKeyAsync(device.seed)
    }
    await new Promise((resolve, reject) => {
      const tx = store.transaction('keys', 'readwrite')
      tx.objectStore('keys').add(device, 'main')
      tx.oncomplete = resolve
      tx.onabort = () => reject(tx.error)
    })
    return device
  } finally {
    store.close()
  }
}

function sign(device, input) {
  return device.key ? crypto.subtle.sign('Ed25519', device.key, input) : signAsync(input, device.seed)
}

function register(device) {
  return new Promise((resolve, reject) => {
    const socket = new WebSocket(registry)
    socket.binaryType = 'arraybuffer'
    let sent = false
    const timer = setTimeout(() => done(false), 9000)
    function done(ok) {
      clearTimeout(timer)
      socket.close()
      if (ok) resolve()
      else reject(new Error('Die Geräte-ID konnte nicht registriert werden.'))
    }
    socket.onerror = () => done(false)
    socket.onclose = () => done(false)
    socket.onmessage = async event => {
      try {
        const data = new Uint8Array(event.data)
        if (sent) return done(data.length === 3 && data[0] === 130 && data[1] === 1 && data[2] === 0)
        if (data.length !== 32) return done(false)
        sent = true
        const payload = field(15, concat(field(1, bytes(device.id)), field(2, device.uuid), field(3, device.publicKey)))
        const signature = await sign(device, concat(domain, data, payload))
        socket.send(concat(new Uint8Array(signature), payload))
      } catch {
        done(false)
      }
    }
  })
}

async function tokenFor(device, pair) {
  const first = await host('inbox', {body:{id:device.id, invite_key:pair.publicKey, purpose:'conference'}})
  const {challenge, nonce} = first.body || {}
  if (first.status !== 200 || typeof challenge !== 'string' || challenge.length > 512 ||
      !/^[A-Za-z0-9_-]{43}$/.test(nonce || '')) throw new Error()
  const signature = device.shared
    ? await sharedIdentity('signInbox', nonce)
    : encode(await sign(device, bytes(`g3-bootstrap-v1:${device.id}:${nonce}`)))
  const answer = await host('inbox', {body:{id:device.id, challenge, signature}})
  if (answer.status !== 200 || typeof answer.body.token !== 'string' ||
      typeof answer.body.key_certificate !== 'string') throw new Error()
  return answer.body
}

const identityMessages = {
  signatureMismatch: 'OpsLinX und OpsTalX benötigen zueinander passende App-Signaturen.',
  upgradeRequired: 'OpsLinX aktualisieren, um dieselbe Geräte-ID zu verwenden.',
  unavailable: 'Die OpsLinX-Geräte-ID ist vorübergehend nicht verfügbar.',
}

async function sharedIdentity(operation, nonce) {
  const result = await host('deviceIdentity', {operation, nonce})
  if (result.state !== 'shared' || !result.value) throw new Error('OpsLinX-Geräte-ID nicht verfügbar.')
  return result.value
}

export async function talxPost(path, body, token, signal) {
  if (location.pathname.startsWith('/__opstalx_app__/') && /^#calendar=\d{10}\.[A-Za-z0-9_-]{43}$/.test(location.hash) &&
      (path === '/vas/redeem' || path === '/vas/rejoin')) {
    path = path.replace('/vas/', '/vas/calendar/')
  }
  const headers = {'Content-Type':'application/json'}
  if (token) headers.Authorization = 'Bearer ' + token
  const timeout = AbortSignal.timeout(10000)
  let controller, abort
  if (signal && !AbortSignal.any) {
    controller = new AbortController()
    abort = () => controller.abort()
    signal.addEventListener('abort', abort, {once:true})
    timeout.addEventListener('abort', abort, {once:true})
    if (signal.aborted) abort()
  }
  const requestSignal = controller?.signal ?? (signal ? AbortSignal.any([signal, timeout]) : timeout)
  try {
    const response = await fetch(talx + path, {method:'POST', headers, body:JSON.stringify(body),
      credentials:'omit', cache:'no-store', redirect:'error', signal:requestSignal})
    return {status:response.status, body:response.ok ? await response.json() : null}
  } finally {
    if (abort) {
      signal.removeEventListener('abort', abort)
      timeout.removeEventListener('abort', abort)
    }
  }
}

export async function startInbox(onId, onInvite, onReady) {
  let device
  let token, certificate, pair, refresh = 0, retryRegistration = 0, pending, busy = false
  function setDevice(next) {
    if (next?.id !== device?.id || next?.shared !== device?.shared) {
      token = null
      pair?.dispose()
      certificate = pair = null
      refresh = retryRegistration = 0
      pending = null
      onInvite(false)
    }
    device = next
    onId(device?.id || '—')
  }

  async function resolveDevice() {
    if (globalThis.OpsTalxNative) {
      const result = await host('deviceIdentity')
      if (result.state === 'shared' && /^[0-9]{6,16}$/.test(result.value)) {
        setDevice({id:result.value, shared:true})
        return
      }
      if (result.state !== 'standalone') {
        setDevice(null)
        return identityMessages[result.state] || identityMessages.unavailable
      }
    }
    if (!device || device.shared) setDevice(await identity())
  }

  async function poll() {
    while (true) {
      try {
        if (!busy && document.visibilityState === 'visible') {
          const issue = await resolveDevice()
          if (issue) {
            onReady(false, issue)
            await wait(5000)
            continue
          }
          if (Date.now() >= refresh) {
            try {
              pair ??= await createInviteKey()
              const proof = await tokenFor(device, pair)
              token = proof.token
              certificate = proof.key_certificate
            } catch {
              if (Date.now() < retryRegistration) throw new Error()
              retryRegistration = Date.now() + 60000
              if (device.shared) {
                await sharedIdentity('register')
                throw new Error()
              }
              await register(device)
              continue
            }
            refresh = Date.now() + 240000
          }
          const response = await talxPost('/vas/inbox', {key_certificate:certificate}, token)
          if (response.status !== 200) {
            refresh = 0
            throw new Error()
          }
          onReady(true)
          pending = response.body.invitation || null
          onInvite(Boolean(pending))
        }
      } catch {
        onReady(false)
      }
      await wait(5000)
    }
  }
  void poll()
  return async decision => {
    if (!pending || busy) return null
    busy = true
    try {
      const result = await talxPost('/vas/inbox', {invitation:pending, decision}, token)
      if (result.status !== 200) throw new Error('Die Einladung ist abgelaufen.')
      pending = null
      onInvite(false)
      if (decision === 'decline') return null
      const code = result.body.room
      const secret = await openInvitation(result.body.sealed, device.id, 'conference', code, pair)
      return {code, secret}
    } finally {
      busy = false
    }
  }
}
