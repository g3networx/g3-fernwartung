import {bytes, urlKey} from './crypto.js'

const prefix = 'OpsTalX/keys/1:'
const identity = /^[a-f0-9]{8}$/
const publicKey = /^[A-Za-z0-9_-]{87}$/
const leaseId = /^[a-f0-9]{64}$/
const decode = value => Uint8Array.from(atob(value.replaceAll('-', '+').replaceAll('_', '/') +
  '='.repeat((4 - value.length % 4) % 4)), c => c.charCodeAt(0))
const signed = value => bytes(JSON.stringify(value))
const subtle = () => crypto.subtle

export async function startRekey(meeting, events, worker, room, secret, state, membership) {
  const local = meeting.myUserId()
  if (!identity.test(local) || !/^[A-Za-z0-9_-]{43}$/.test(secret)) throw new Error('Ungültige Raumidentität.')
  const pair = membership.pair ??= await subtle().generateKey({name:'ECDH', namedCurve:'P-256'}, false, ['deriveBits'])
  const pub = urlKey(await subtle().exportKey('raw', pair.publicKey))
  const proofKey = await subtle().importKey('raw', decode(secret), {name:'HMAC', hash:'SHA-256'}, false, ['sign','verify'])
  const transcript = (id, key) => signed(['hello',room,id,key])
  const hello = {kind:'hello', pub, proof:urlKey(await subtle().sign('HMAC', proofKey, transcript(local, pub)))}
  const lease = await state.claim(pub, local)
  if (leaseId.test(lease || '')) hello.lease = lease
  const peers = new Map(), revoked = new Set(), present = new Set()
  let ended = false, blocked = false, revision = 0, epoch = -1, senderKey, senderCryptoKey
  let queued = Promise.resolve(), pending = new Set(), timer, installed = false

  const send = message => meeting.sendMessage(prefix + JSON.stringify(message))
  const enqueue = operation => {
    queued = queued.then(() => !ended && operation()).catch(() => {
      if (ended) return
      suspend()
      state.message('Schlüsselwechsel fehlgeschlagen. Medien sind pausiert.')
    })
  }
  function suspend() {
    installed = false
    worker.postMessage({operation:'talxPause'})
    state.pause()
  }
  const index = value => value % 16
  const importMedia = key => subtle().importKey('raw', key, 'AES-GCM', false, ['encrypt','decrypt'])
  function release() {
    if (ended || blocked || pending.size || installed || !senderCryptoKey) return
    worker.postMessage({operation:'talxKey', id:'outbound', key:senderCryptoKey, index:index(epoch), epoch})
  }
  const acknowledgement = event => {
    if (!ended && !blocked && event.data?.talxInstalled === epoch && !pending.size) {
      installed = true
      state.resume()
    }
  }
  const additional = (kind, from, to, value) => signed([kind,room,from,to,value])
  async function envelope(kind, to, channel, value, payload) {
    const iv = crypto.getRandomValues(new Uint8Array(12))
    const body = await subtle().encrypt({name:'AES-GCM', iv, additionalData:additional(kind,local,to,value)}, channel, payload)
    if (ended || !present.has(to) || revoked.has(to)) return
    send({kind, to, epoch:value, iv:urlKey(iv), box:urlKey(body)})
  }
  async function sendKey(id) {
    if (!blocked && senderKey && peers.has(id)) await envelope('key', id, peers.get(id).channel, epoch, senderKey)
  }
  async function rotate() {
    suspend()
    const before = revision
    epoch++
    senderKey?.fill(0)
    senderKey = crypto.getRandomValues(new Uint8Array(32))
    senderCryptoKey = await importMedia(senderKey)
    if (ended || before !== revision) return
    pending = new Set(peers.keys())
    blocked = false
    state.epoch(epoch, membership.closed)
    await Promise.all([...pending].map(sendKey))
    release()
  }
  async function acceptHello(id, message) {
    if (peers.has(id) || !publicKey.test(message.pub || '') ||
        !/^[A-Za-z0-9_-]{43}$/.test(message.proof || '')) return
    // A public key alone does not readmit a former member. The original lease
    // must still be active and specifically name this new signaling endpoint.
    const knownLease = membership.known.get(message.pub)
    if (membership.closed && (!knownLease || knownLease !== message.lease)) return
    if (!await subtle().verify('HMAC', proofKey, decode(message.proof), transcript(id,message.pub))) return
    const verifiedLease = leaseId.test(message.lease || '') && await state.check(message.pub, id, message.lease)
    if (message.lease !== undefined && !verifiedLease) return
    if (membership.closed && (!verifiedLease || membership.known.get(message.pub) !== message.lease)) return
    const other = await subtle().importKey('raw', decode(message.pub), {name:'ECDH',namedCurve:'P-256'}, false, [])
    const shared = await subtle().deriveBits({name:'ECDH',public:other}, pair.privateKey, 256)
    const material = await subtle().importKey('raw', shared, 'HKDF', false, ['deriveKey'])
    const endpoints = [[local,pub], [id,message.pub]].sort((a,b) => a[0].localeCompare(b[0]))
    const channel = await subtle().deriveKey(
      {name:'HKDF',hash:'SHA-256',salt:bytes(room),info:signed(['pair',...endpoints])},
      material,{name:'AES-GCM',length:256},false,['encrypt','decrypt'])
    const sameLease = verifiedLease && membership.known.get(message.pub) === message.lease
    if (ended || (membership.closed && !sameLease) || revoked.has(id) || !present.has(id)) return
    const previous = [...peers].find(([,peer]) => peer.pub === message.pub)
    if (previous) {
      if (!sameLease) return
      // Signaling may still list the old endpoint during an unclean disconnect.
      // Revoke its key before accepting the authenticated replacement.
      left(previous[0])
    }
    peers.set(id,{channel,pub:message.pub,lease:verifiedLease ? message.lease : undefined,received:-1})
    send(hello)
    pending.add(id)
    await sendKey(id)
  }
  async function receive(id, data) {
    if (!identity.test(id) || id === local || !present.has(id) || revoked.has(id) ||
        typeof data !== 'string' || !data.startsWith(prefix) || data.length > 512) return
    let message
    try { message = JSON.parse(data.slice(prefix.length)) } catch { return }
    if (message?.kind === 'hello') {
      try { await acceptHello(id,message) } catch { /* Reject invalid public points. */ }
      return
    }
    const peer = peers.get(id)
    if (!peer || message?.to !== local || !['key','ack'].includes(message.kind) ||
        !Number.isSafeInteger(message.epoch) || message.epoch < 0 ||
        !/^[A-Za-z0-9_-]{16}$/.test(message.iv || '') ||
        !/^[A-Za-z0-9_-]{22,64}$/.test(message.box || '')) return
    let plaintext
    try {
      plaintext = await subtle().decrypt({name:'AES-GCM',iv:decode(message.iv),
        additionalData:additional(message.kind,id,local,message.epoch)},peer.channel,decode(message.box))
    } catch { return }
    if (ended || revoked.has(id) || !present.has(id)) return
    if (message.kind === 'ack' && plaintext.byteLength === 0 && message.epoch === epoch) {
      if (peer.lease) membership.known.set(peer.pub,peer.lease)
      const acknowledged = pending.delete(id)
      release()
      if (acknowledged) state.authenticated()
    } else if (message.kind === 'key' && plaintext.byteLength === 32 && message.epoch >= peer.received) {
      if (message.epoch > peer.received) {
        const key = await importMedia(plaintext)
        if (ended || revoked.has(id) || !present.has(id)) return
        worker.postMessage({operation:'talxKey',id,key,index:index(message.epoch)})
        peer.received = message.epoch
      }
      await envelope('ack',id,peer.channel,message.epoch,new Uint8Array(0))
    }
  }
  const joined = id => {
    if (!identity.test(id)) return
    present.add(id)
    send(hello)
  }
  const left = id => {
    present.delete(id)
    revoked.add(id)
    if (peers.delete(id)) {
      membership.closed = true
      blocked = true
      revision++
      suspend()
      worker.postMessage({operation:'talxRemove',id})
      enqueue(rotate)
    }
    state.retire(id)
  }
  const message = (id, data) => enqueue(() => receive(id,data))
  worker.addEventListener('message', acknowledgement)
  meeting.on(events.MESSAGE_RECEIVED,message)
  meeting.on(events.USER_JOINED,joined)
  meeting.on(events.USER_LEFT,left)
  for (const peer of meeting.getParticipants()) present.add(peer.getId())
  await rotate()
  send(hello)
  timer = setInterval(() => enqueue(async () => {
    if ([...present].some(id => !peers.has(id))) send(hello)
    await Promise.all([...pending].map(sendKey))
  }),1400)
  return {
    get ready() { return installed },
    get authenticatedPeers() { return peers.size - pending.size },
    stop() {
      ended = true
      clearInterval(timer)
      senderKey?.fill(0)
      worker.removeEventListener('message',acknowledgement)
      meeting.off(events.MESSAGE_RECEIVED,message)
      meeting.off(events.USER_JOINED,joined)
      meeting.off(events.USER_LEFT,left)
      peers.clear()
    }
  }
}
