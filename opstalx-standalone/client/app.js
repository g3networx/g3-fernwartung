import {newSecret, parsePrivateInvite, roomCode} from './crypto.js'
import {host, onConferenceTarget, onDirectoryContact, onPortalGrant} from './native.js'
import {startInbox, talxPost} from './inbox.js'
import {startRekey} from './rekey.js'
import {sealInvitation, verifyInviteKey} from './secure-invite.js'

const get = id => document.getElementById(id)
const roomFormat = /^[a-f0-9]{32}$/
const codeFormat = /^\d{10}$/
const ticketFormat = /^[A-Za-z0-9_-]{43}$/
const endpoint = 'talx.opslinx.de'
let current, joining = false, recovering, respond
let nextInviteTarget = ''
let mediaWorker
const remote = new Map()
const attached = new WeakSet()
const captured = new WeakSet()
const sender = globalThis.RTCRtpSender?.prototype
const encoded = sender?.createEncodedStreams
const WorkerImplementation = globalThis.Worker
if (WorkerImplementation) globalThis.Worker = class extends WorkerImplementation {
  constructor(url, options) {
    super(url, options)
    if (options?.name === 'E2EE Worker') mediaWorker = this
  }
}
if (encoded) {
  sender.createEncodedStreams = function () {
    const streams = encoded.call(this)
    attached.add(this)
    return streams
  }
}
const protectedSender = sender => Boolean(sender.transform) || attached.has(sender)
const connection = globalThis.RTCPeerConnection?.prototype
for (const name of ['addTrack', 'addTransceiver']) {
  const original = connection?.[name]
  if (original) connection[name] = function (track, ...args) {
    if (captured.has(track)) track.enabled = false
    return original.call(this, track, ...args)
  }
}
const replaceTrack = sender?.replaceTrack
if (replaceTrack) sender.replaceTrack = function (track) {
  if (captured.has(track) && !protectedSender(this)) track.enabled = false
  return replaceTrack.call(this, track)
}
const trackPrototype = globalThis.MediaStreamTrack?.prototype
const cloneTrack = trackPrototype?.clone
if (cloneTrack) trackPrototype.clone = function () {
  const clone = cloneTrack.call(this)
  if (captured.has(this)) {
    clone.enabled = false
    captured.add(clone)
  }
  return clone
}

function status(message) {
  get('status').textContent = message
}

function onForm(id, callback) {
  get(id).addEventListener('submit', event => {
    event.preventDefault()
    void callback().catch(error => status(error.message))
  })
}

function usable() {
  return isSecureContext && crypto.subtle && navigator.mediaDevices &&
    (typeof globalThis.RTCRtpScriptTransform === 'function' || encoded)
}

function waitEvent(source, good, bad, signal) {
  return new Promise((resolve, reject) => {
    function finish(success) {
      clearTimeout(timer)
      source.removeEventListener(good, successHandler)
      source.removeEventListener(bad, errorHandler)
      signal?.removeEventListener('abort', errorHandler)
      if (success) resolve()
      else reject(new Error('Die Konferenzverbindung konnte nicht aufgebaut werden.'))
    }
    const successHandler = () => finish(true)
    const errorHandler = () => finish(false)
    const timer = setTimeout(errorHandler, 18000)
    source.addEventListener(good, successHandler)
    source.addEventListener(bad, errorHandler)
    if (signal?.aborted) errorHandler()
    else signal?.addEventListener('abort', errorHandler, {once:true})
  })
}

function attach(track) {
  if (track.isLocal() || remote.has(track) || current?.retired?.has(track.getParticipantId())) return
  const element = document.createElement(track.getType() === 'video' ? 'video' : 'audio')
  element.autoplay = true
  element.playsInline = true
  if (track.getType() === 'video') element.muted = true
  const play = () => {
    if (element.isConnected && element.paused) void element.play().catch(() => {})
  }
  const nativeTrack = track.getTrack()
  element.addEventListener('loadedmetadata', play)
  nativeTrack.addEventListener('unmute', play)
  get('media').append(element)
  remote.set(track, {element, nativeTrack, play})
  track.attach(element)
  play()
}

function detach(track) {
  const playback = remote.get(track)
  if (!playback) return
  const {element, nativeTrack, play} = playback
  element.removeEventListener('loadedmetadata', play)
  nativeTrack.removeEventListener('unmute', play)
  try { track.detach(element) } catch { /* Jitsi can detach the old element first. */ } finally {
    element.remove()
    remote.delete(track)
  }
}

async function enter(room, code, secret, jwt, recovery) {
  if (joining || current || (recovering && recovery !== recovering)) {
    throw new Error('Eine Konferenz läuft bereits.')
  }
  if (!usable()) throw new Error('Diese WebView unterstützt keine Ende-zu-Ende-verschlüsselten Medien.')
  joining = true
  const session = recovery?.session ?? {
    room, code, secret, jwt, enabledMedia:new Set(), retired:new Set(),
    membership:{closed:false, known:new Map()},
  }
  const signal = recovery?.controller.signal
  let connection, meeting, call
  try {
    signal?.throwIfAborted()
    if (!/^[A-Za-z0-9_-]{43}$/.test(secret)) throw new Error('Der E2EE-Schlüssel ist ungültig.')
    const jitsi = globalThis.JitsiMeetJS
    jitsi.init({disableAudioLevels:true, disableThirdPartyRequests:true})
    jitsi.setLogLevel(jitsi.logLevels.ERROR)
    connection = new jitsi.JitsiConnection(null, jwt || null, {
      serviceUrl:`https://${endpoint}/http-bind`,
      hosts:{domain:endpoint, anonymousdomain:'guest.' + endpoint, muc:'conference.' + endpoint},
      clientNode:'http://jitsi.org/jitsimeet'
    })
    const c = jitsi.events.connection, e = jitsi.events.conference
    const ready = waitEvent(connection, c.CONNECTION_ESTABLISHED, c.CONNECTION_FAILED, signal)
    connection.connect()
    await ready
    meeting = connection.initJitsiConference(room, {
      p2p:{enabled:false},
      e2ee:{externallyManagedKey:true},
      enableEncodedTransformSupport:true,
      disableAudioLevels:true,
      channelLastN:-1,
      disableSimulcast:true,
      videoQuality:{preferredCodec:'VP8', codecPreferenceOrder:['VP8']},
    })
    if (!meeting.isE2EESupported() || !mediaWorker) throw new Error('E2EE ist in diesem Client nicht verfügbar.')
    meeting.toggleE2EE(true)
    if (!meeting.isE2EEEnabled()) throw new Error('E2EE konnte nicht aktiviert werden.')
    meeting.on(e.TRACK_ADDED, attach)
    meeting.on(e.TRACK_REMOVED, detach)
    const joined = waitEvent(meeting, e.CONFERENCE_JOINED, e.CONFERENCE_FAILED, signal)
    meeting.join()
    await joined
    const endpointId = meeting.myUserId()
    if (session.endpointId && endpointId !== session.endpointId) session.retired.add(session.endpointId)
    session.endpointId = endpointId
    for (const track of remote.keys()) {
      if (session.retired.has(track.getParticipantId())) detach(track)
    }
    meeting.setReceiverConstraints({lastN:-1,defaultConstraints:{maxHeight:360}})
    const canInvite = jwt && !calendarInvite && !session.membership.closed
    call = {meeting, connection, jwt, session, worker:mediaWorker,
      invitation:canInvite ? `opstalx:join/${code}#${secret}` : null,
      tracks:new Map(), suspended:new Set(), restore:new Set(recovery?.restore), retired:new Set(session.retired)}
    current = call
    watchConnection(call, c, e)
    get('entry').hidden = true
    get('session').hidden = false
    get('moderator').hidden = !canInvite
    if (canInvite && nextInviteTarget) {
      get('target').value = nextInviteTarget
      nextInviteTarget = ''
    }
    get('activeCode').textContent = code
    status('E2EE aktiv. Der Medienkanal wird eingerichtet.')
    await keepRejoinTicket(call)
    call.rekey = await startRekey(meeting,e,call.worker,room,secret,{
      async claim(peer, endpoint) {
        if (!session.ticket) return
        try {
          const {status, body} = await talxPost('/vas/rejoin',
            {action:'claim',ticket:session.ticket,peer,endpoint}, undefined, signal)
          if (status === 200 && /^[a-f0-9]{64}$/.test(body?.lease || '')) return body.lease
        } catch (error) {
          if (recovery) throw error
        }
        if (recovery && session.membership.known.size) {
          throw new Error('Die Wiederbeitrittsberechtigung konnte nicht bestätigt werden.')
        }
      },
      async check(peer, endpoint, lease) {
        const result = await talxPost('/vas/rejoin', {action:'check',room,peer,endpoint,lease},
          undefined, signal)
        return result.status === 200
      },
      message:message => { if (current === call) status(message) },
      pause() {
        if (current !== call) return
        get('audio').disabled = get('video').disabled = true
        get('keyState').dataset.ready = 'false'
        for (const track of call.tracks.values()) {
          const native = track.getTrack()
          if (native.enabled) call.suspended.add(native)
          native.enabled = false
        }
      },
      resume() {
        if (current !== call) return
        get('audio').disabled = get('video').disabled = false
        get('keyState').dataset.ready = 'true'
        get('keyState').textContent = 'Ende-zu-Ende verschlüsselt'
        for (const playback of remote.values()) playback.play()
        void restoreMedia(call)
      },
      authenticated() { void restoreMedia(call) },
      retire(participant) {
        call.retired.add(participant)
        for (const track of remote.keys()) {
          if (track.getParticipantId() === participant) detach(track)
        }
      },
      epoch(epoch, closed) {
        if (current !== call) return
        get('keyState').dataset.epoch = epoch
        get('keyState').dataset.ready = 'false'
        get('keyState').textContent = 'Schlüssel werden aktualisiert …'
        if (closed) {
          get('moderator').hidden = true
          call.invitation = null
        }
      },
    }, session.membership)
    signal?.throwIfAborted()
    if (call.interrupted) throw new Error('Die Konferenzverbindung wurde getrennt.')
    call.ticketTimer = setInterval(() => void keepRejoinTicket(call), 60000)
  } catch (error) {
    await dispose(call ?? {meeting,connection,worker:mediaWorker,tracks:new Map()})
    if (!recovery) resetSession()
    throw error
  } finally {
    joining = false
  }
}

function senders(meeting, nativeTrack) {
  return meeting.getMediaSessions().flatMap(session =>
    session.peerconnection.peerconnection.getSenders().filter(sender => sender.track === nativeTrack))
}

async function media(kind, restoring = false) {
  const call = current
  if (!call) return
  if (!restoring) call.restore.delete(kind)
  const button = get(kind)
  const name = kind === 'audio' ? 'Mikrofon' : 'Kamera'
  button.disabled = true
  let track
  try {
    track = call.tracks.get(kind)
    if (track) {
      call.session.enabledMedia.delete(kind)
      track.getTrack().enabled = false
      call.suspended.delete(track.getTrack())
      call.tracks.delete(kind)
      await call.meeting.removeTrack(track)
      await track.dispose()
      button.textContent = name + ' einschalten'
      return true
    }
    const created = await globalThis.JitsiMeetJS.createLocalTracks({devices:[kind]})
    track = created[0]
    const nativeTrack = track.getTrack()
    captured.add(nativeTrack)
    nativeTrack.enabled = false
    if (current !== call || !call.meeting.isE2EEEnabled() || !call.rekey?.ready) throw new Error()
    await call.meeting.addTrack(track)
    for (let attempt = 0; attempt < 40 && current === call; attempt++) {
      const peers = senders(call.meeting, nativeTrack)
      if (call.rekey.ready && peers.length > 0 && peers.every(protectedSender)) {
        // Mirror the signaling part of unmute in the bundled Jitsi SDK.
        // Its Chromium camera unmute opens a new track, bypassing this sender check.
        const conference = call.meeting
        if (typeof track._sendMuteStatus !== 'function' ||
            (track.isVideoTrack() && typeof conference._sendBridgeVideoTypeMessage !== 'function')) {
          throw new Error('Jitsi mute signaling is unavailable.')
        }
        call.tracks.set(kind, track)
        call.session.enabledMedia.add(kind)
        nativeTrack.enabled = true
        track._sendMuteStatus(false)
        if (track.isVideoTrack()) conference._sendBridgeVideoTypeMessage(track)
        track.emit(globalThis.JitsiMeetJS.events.track.TRACK_MUTE_CHANGED, track)
        button.textContent = name + ' ausschalten'
        return true
      }
      await new Promise(resolve => setTimeout(resolve, 250))
    }
    throw new Error()
  } catch {
    if (track) {
      call.tracks.delete(kind)
      call.suspended.delete(track.getTrack())
      track.getTrack().enabled = false
      await call.meeting.removeTrack(track).catch(() => {})
      await track.dispose().catch(() => {})
    }
    if (current === call && !restoring) status(name + ' blieb ausgeschaltet. Der geschützte Medienkanal ist nicht bereit.')
    return false
  } finally {
    if (current === call) button.disabled = !call.rekey?.ready
  }
}

function resetMedia() {
  for (const [kind,label] of [['audio','Mikrofon'], ['video','Kamera']]) {
    get(kind).disabled = true
    get(kind).textContent = label + ' einschalten'
  }
  get('keyState').dataset.ready = 'false'
}

function resetSession() {
  resetMedia()
  get('joinLink').value = ''
  get('target').value = ''
  get('moderator').hidden = true
  get('session').hidden = true
  get('entry').hidden = false
}

async function dispose(call) {
  clearTimeout(call.restoreTimer)
  if (current === call) current = null
  clearInterval(call.ticketTimer)
  call.unwatch?.()
  call.rekey?.stop()
  for (const track of call.tracks.values()) track.getTrack().enabled = false
  call.worker?.terminate()
  if (mediaWorker === call.worker) mediaWorker = null
  call.invitation = null
  for (const track of remote.keys()) {
    try { detach(track) } catch { /* The track may already have been detached by Jitsi. */ }
  }
  // The dead signaling transport may never acknowledge the old leave.
  await Promise.race([
    Promise.allSettled([...call.tracks.values()].map(async track => track.dispose())).then(
      () => call.meeting?.leave()).catch(() => {}),
    new Promise(resolve => setTimeout(resolve, 750)),
  ])
  try { call.connection?.disconnect() } catch { /* The transport is already closed. */ }
}

async function keepRejoinTicket(call) {
  const {session} = call
  if (current !== call || session.ended || session.ticketRequest) return
  session.ticketRequest = true
  try {
    if (session.ticket) {
      await talxPost('/vas/rejoin', {ticket:session.ticket, action:'keep'})
    } else {
      const {status,body} = await talxPost('/vas/rejoin', {room:session.room, code:session.code}, session.jwt)
      if (status === 200 && ticketFormat.test(body?.ticket)) {
        session.ticket = body.ticket
        if (session.ended) revokeRejoinTicket(session)
      }
    }
  } catch { /* Retry at the next heartbeat. */ }
  finally { session.ticketRequest = false }
}

function revokeRejoinTicket(session) {
  session.ended = true
  const ticket = session.ticket
  session.ticket = undefined
  if (ticket) return talxPost('/vas/rejoin', {ticket,action:'leave'}).catch(() => {})
}

function watchConnection(call, connectionEvents, conferenceEvents) {
  const {connection, meeting} = call
  const retryable = new Set([
    'conference.connectionError', 'conference.iceFailed', 'conference.videobridgeNotAvailable',
  ])
  const denied = new Set(['connection.passwordRequired', 'connection.notLiveError', 'connection.timeLimitError'])
  let interrupted
  const restored = () => clearTimeout(interrupted)
  const failed = (retry, message) => {
    if (current !== call) return
    if (joining) {
      call.interrupted = true
      if (!retry && recovering) {
        recovering.terminal = message
        recovering.controller.abort()
      }
      return
    }
    if (retry) void rejoin(call)
    else void leave(message)
  }
  const disconnected = () => failed(true)
  const connectionFailed = reason => failed(!denied.has(reason), 'Die Konferenzverbindung wurde beendet.')
  const conferenceFailed = reason => failed(retryable.has(reason), 'Die Konferenzverbindung wurde beendet.')
  const kicked = () => failed(false, 'Du wurdest aus der Konferenz entfernt.')
  const connectionInterrupted = () => {
    restored()
    interrupted = setTimeout(disconnected, 12000)
  }
  connection.addEventListener(connectionEvents.CONNECTION_DISCONNECTED, disconnected)
  connection.addEventListener(connectionEvents.CONNECTION_FAILED, connectionFailed)
  meeting.on(conferenceEvents.CONFERENCE_FAILED, conferenceFailed)
  meeting.on(conferenceEvents.KICKED, kicked)
  meeting.on(conferenceEvents.CONNECTION_INTERRUPTED, connectionInterrupted)
  meeting.on(conferenceEvents.CONNECTION_RESTORED, restored)
  call.unwatch = () => {
    restored()
    connection.removeEventListener(connectionEvents.CONNECTION_DISCONNECTED, disconnected)
    connection.removeEventListener(connectionEvents.CONNECTION_FAILED, connectionFailed)
    meeting.off(conferenceEvents.CONFERENCE_FAILED, conferenceFailed)
    meeting.off(conferenceEvents.KICKED, kicked)
    meeting.off(conferenceEvents.CONNECTION_INTERRUPTED, connectionInterrupted)
    meeting.off(conferenceEvents.CONNECTION_RESTORED, restored)
    meeting.off(conferenceEvents.TRACK_ADDED, attach)
    meeting.off(conferenceEvents.TRACK_REMOVED, detach)
  }
}

async function restoreMedia(call) {
  if (current !== call || call.restoring || (!call.restore.size && !call.suspended.size) ||
      !call.rekey?.ready || !call.rekey.authenticatedPeers) return
  clearTimeout(call.restoreTimer)
  call.restoring = true
  try {
    for (const track of call.suspended) {
      const peers = senders(call.meeting, track)
      if (track.readyState === 'ended' || ![...call.tracks.values()].some(local => local.getTrack() === track)) {
        call.suspended.delete(track)
      } else if (peers.length && peers.every(protectedSender)) {
        track.enabled = true
        call.suspended.delete(track)
      }
    }
    for (const kind of call.restore) {
      if (current !== call || !call.rekey.ready || !call.rekey.authenticatedPeers) break
      if (call.tracks.has(kind) || await media(kind, true)) call.restore.delete(kind)
    }
  } finally {
    call.restoring = false
    if (current === call && (call.restore.size || call.suspended.size)) {
      call.restoreAttempts = (call.restoreAttempts ?? 0) + 1
      if (call.restoreAttempts < 5) {
        call.restoreTimer = setTimeout(() => void restoreMedia(call), 750)
      } else {
        status('Bild oder Ton konnte nach dem Wiederbeitritt nicht automatisch wiederhergestellt werden.')
      }
    } else {
      call.restoreAttempts = 0
    }
  }
}

async function rejoin(call) {
  if (current !== call || recovering) return
  const session = call.session
  const controller = new AbortController()
  const recovery = {session, controller, restore:new Set(session.enabledMedia)}
  recovering = recovery
  const timer = setTimeout(() => controller.abort(), 120000)
  let resumed = false, missing = false
  resetMedia()
  get('moderator').hidden = true
  get('keyState').textContent = 'Medien pausiert'
  status('Verbindung unterbrochen. Der Wiederbeitritt läuft …')
  try {
    await dispose(call)
    let delay = 1000
    while (!controller.signal.aborted) {
      try {
        const usingTicket = Boolean(session.ticket)
        const result = usingTicket
          ? await talxPost('/vas/rejoin', {ticket:session.ticket,action:'join'}, undefined, controller.signal)
          : await talxPost('/vas/redeem', {code:session.code}, undefined, controller.signal)
        controller.signal.throwIfAborted()
        if (result.status === 404 || (result.status === 200 && result.body?.room !== session.room)) {
          missing = true
          break
        }
        if (result.status === 200) {
          if (usingTicket && session.jwt) {
            if (typeof result.body.jwt !== 'string' || !/^[A-Za-z0-9_.-]+$/.test(result.body.jwt)) {
              missing = true
              break
            }
            session.jwt = result.body.jwt
          }
          await enter(session.room, session.code, session.secret, session.jwt, recovery)
          resumed = true
          status('Wieder mit derselben Konferenz verbunden.')
          void restoreMedia(current)
          return
        }
      } catch {
        // The elected origin or the network may still be coming back.
      }
      if (controller.signal.aborted) break
      await new Promise(resolve => {
        const done = () => {
          clearTimeout(retry)
          controller.signal.removeEventListener('abort', done)
          resolve()
        }
        const retry = setTimeout(done, delay)
        controller.signal.addEventListener('abort', done, {once:true})
      })
      delay = Math.min(delay * 2, 8000)
    }
  } finally {
    clearTimeout(timer)
    recovering = null
    if (!resumed) {
      revokeRejoinTicket(session)
      resetSession()
      status(recovery.terminal ?? (recovery.cancelled ? 'Konferenz verlassen.' : missing ? 'Der Raum ist nicht mehr verfügbar.' :
        'Die Verbindung konnte nicht wiederhergestellt werden.'))
    }
  }
}

async function leave(message) {
  if (recovering) {
    recovering.cancelled = true
    recovering.controller.abort()
    return
  }
  const call = current
  if (!call) return
  for (const track of call.tracks.values()) track.getTrack().enabled = false
  const revoked = revokeRejoinTicket(call.session)
  joining = true
  resetMedia()
  try {
    if (revoked) await Promise.race([revoked, new Promise(resolve => setTimeout(resolve, 750))])
    await dispose(call)
  } finally {
    joining = false
    resetSession()
    status(message)
  }
}

async function organize(link) {
  const url = new URL(link)
  if (url.origin !== `https://${endpoint}` || url.pathname !== '/vas/launch' || url.search ||
      !/^#grant=[A-Za-z0-9_-]{1,1000}\.[A-Za-z0-9_-]{86}$/.test(url.hash)) {
    throw new Error('Der Portal-Freigabelink ist ungültig.')
  }
  return organizeGrant(url.hash.slice(7))
}

async function organizeGrant(grant) {
  if (current || joining || recovering) throw new Error('Eine Konferenz läuft bereits.')
  if (!usable()) throw new Error('Diese WebView unterstützt keine Ende-zu-Ende-verschlüsselten Medien.')
  const result = await talxPost('/vas/redeem', {grant})
  const match = /^\/vas\/\?room=([a-f0-9]{32})#jwt=([A-Za-z0-9_.-]+)$/.exec(result.body?.url || '')
  if (result.status !== 200 || !match || !codeFormat.test(result.body.code)) {
    throw new Error('Die Portal-Freigabe ist ungültig oder abgelaufen.')
  }
  return enter(match[1], result.body.code, newSecret(), match[2])
}

onForm('join', async () => {
  const {code, secret} = parsePrivateInvite(get('joinLink').value)
  get('joinLink').value = ''
  await joinPrivateRoom(code, secret)
})

async function joinPrivateRoom(code, secret) {
  const result = await talxPost('/vas/redeem', {code})
  const room = result.body?.room
  if (!roomFormat.test(room || '')) throw new Error('Der Raum ist nicht verfügbar.')
  await enter(room, code, secret, null)
}
get('shareInvite').onclick = async () => {
  if (!current?.invitation) return
  try {
    await navigator.clipboard.writeText(current.invitation)
    status('Geschützten Einladungslink kopiert.')
  } catch {
    status('Der Einladungslink konnte nicht kopiert werden.')
  }
}
onForm('organize', () => {
  const link = get('grant').value
  get('grant').value = ''
  return organize(link)
})
onForm('invite', async () => {
  const id = roomCode(get('target').value)
  const call = current
  if (!call?.jwt || !call.invitation || !/^[0-9]{6,16}$/.test(id)) throw new Error('Die Geräte-ID ist ungültig.')
  const key = await talxPost('/vas/invite', {id,purpose:'conference',action:'key'}, call.jwt)
  if (key.status !== 200) throw new Error('Die Konferenz-App des Gasts muss geöffnet sein und geschützte Einladungen unterstützen.')
  const publicKey = await verifyInviteKey(key.body.key_certificate,id,'conference')
  const {code, secret} = parsePrivateInvite(call.invitation)
  const sealed = await sealInvitation(secret,id,'conference',code,publicKey)
  if (current !== call || !call.invitation) return
  const result = await talxPost('/vas/invite', {id,purpose:'conference',sealed}, call.jwt)
  if (result.status !== 200 || !result.body.queued) {
    throw new Error('Die Einladung konnte nicht zugestellt werden. Die App muss beim Gast geöffnet sein.')
  }
  status('Geschützte Einladung gesendet.')
})
get('portal').onclick = () => host('portal').catch(error => status(error.message))
if (globalThis.chrome?.webview) {
  for (const id of ['directory', 'inviteDirectory']) {
    const button = get(id)
    button.hidden = false
    button.onclick = () => host('directory').catch(error => status(error.message))
  }
  onDirectoryContact(id => {
    if (typeof id !== 'string' || !/^[0-9]{6,16}$/.test(id)) return
    if (current?.jwt && !get('moderator').hidden) {
      get('target').value = id
      get('target').focus()
      status('Geräte-ID aus dem Kundenadressbuch übernommen.')
    } else {
      nextInviteTarget = id
      status('Geräte-ID für die nächste eigene Konferenz übernommen.')
    }
  })
}
let offeredUpdate
get('update').onclick = async () => {
  const button = get('update')
  const output = get('updateStatus')
  button.disabled = true
  offeredUpdate = null
  get('installUpdate').hidden = true
  output.textContent = 'Updateprüfung läuft …'
  try {
    const {platform, build} = await host('updateInfo')
    const response = await fetch(`https://${endpoint}/opstalx-update/update.json`, {
      cache:'no-store', credentials:'omit', redirect:'error', signal:AbortSignal.timeout(10000),
    })
    if (!response.ok) throw new Error()
    const feed = await response.json()
    const release = feed.platforms?.[platform]
    if (feed.schema !== 1 || feed.product !== 'opstalx' || !Number.isSafeInteger(build) ||
        !Number.isSafeInteger(release?.build) || release.build < 1 ||
        !/^[0-9]+\.[0-9]+\.[0-9]+$/.test(release.version || '')) throw new Error()
    if (release.build > build) {
      output.textContent = `OpsTalX ${release.version} ist verfügbar.`
      const suffix = platform === 'android-arm64' ? '.apk' : '-Setup.exe'
      if (release.file === 'OpsTalX-' + release.version + suffix &&
          /^[a-f0-9]{64}$/.test(release.sha256 || '')) {
        offeredUpdate = release
        get('installUpdate').hidden = false
      }
    } else {
      output.textContent = 'OpsTalX ist aktuell.'
    }
  } catch {
    output.textContent = 'OpsTalX-Updateprüfung derzeit nicht möglich.'
  } finally {
    button.disabled = false
  }
}
get('installUpdate').onclick = async () => {
  if (!offeredUpdate || current || joining) return
  const button = get('installUpdate'), check = get('update')
  button.disabled = check.disabled = true
  const output = get('updateStatus')
  output.textContent = 'Update wird geladen und geprüft …'
  try {
    const {build, version, file, sha256} = offeredUpdate
    const {needsPermission} = await host('installUpdate', {build, version, file, sha256})
    output.textContent = needsPermission
      ? 'Erlaube die Installation aus dieser Quelle und starte das Update erneut.'
      : 'Installationsprogramm geöffnet.'
  } catch (error) {
    const failures = {
      metadata: 'Der Update-Feed enthält ungültige Paketdaten.',
      integrity: 'Die Prüfsumme des Downloads stimmt nicht.',
      package: 'Die heruntergeladene APK passt nicht zur angebotenen Version.',
      signature: 'Die APK-Signatur unterscheidet sich von der installierten App. Eine ältere Laborversion muss einmalig durch die Release-APK ersetzt werden.',
      tls: 'Die sichere Verbindung zum Update-Server konnte nicht aufgebaut werden.',
      download: 'Das Update konnte nicht heruntergeladen werden.',
      installer: 'Der Android-Paketinstaller konnte nicht geöffnet werden.',
    }
    output.textContent = failures[error.code] || 'Das Update konnte nicht geladen oder verifiziert werden.'
  } finally {
    button.disabled = check.disabled = false
  }
}
onPortalGrant(link => void organize(link).catch(error => status(error.message)))
let openingConference = false
async function launchConferenceFor(id, grant) {
  if (typeof id !== 'string' || !/^[0-9]{6,16}$/.test(id)) return
  if (current?.jwt && !get('moderator').hidden) {
    get('target').value = id
    get('target').focus()
    status(`Geräte-ID ${id} als Einladungsziel übernommen.`)
    return
  }
  if (openingConference) return
  nextInviteTarget = id
  status(`Geräte-ID ${id} für die nächste eigene Konferenz übernommen.`)
  if (current || joining || recovering) return
  if (typeof grant !== 'string') {
    await host('portal')
    return
  }
  if (!/^[A-Za-z0-9_-]{1,1000}\.[A-Za-z0-9_-]{86}$/.test(grant)) {
    throw new Error('Die Konferenzfreigabe ist ungültig.')
  }
  openingConference = true
  try {
    await organizeGrant(grant)
  } finally {
    openingConference = false
  }
}
onConferenceTarget((id, grant) =>
  void launchConferenceFor(id, grant).catch(error => status(error.message)))
const calendarInvite = /^#calendar=([0-9]{10})\.([A-Za-z0-9_-]{43})$/.exec(location.hash)
if (calendarInvite) {
  const [, code, secret] = calendarInvite
  const portal = 'https://linx.g3nx.net'
  const controls = get('calendar-join')
  const moderator = get('calendar-organizer')
  controls.hidden = false
  get('join').hidden = true
  for (const id of ['portal', 'directory', 'update', 'push-status']) get(id).hidden = true
  get('organize').parentElement.hidden = true
  get('calendar-guest').onclick = () => joinPrivateRoom(code, secret).catch(error => status(error.message))
  let pending
  moderator.onclick = () => {
    pending?.window.close()
    const state = crypto.randomUUID().replaceAll('-', '')
    const url = new URL('/opstalx/calendar/planner', portal)
    url.search = new URLSearchParams({mode:'moderate', code, state})
    const popup = window.open(url, '_blank', 'popup,width=560,height=520')
    if (popup) pending = {window:popup, state}
    else status('Das Anmeldefenster konnte nicht geöffnet werden.')
  }
  window.addEventListener('message', event => {
    if (!pending || event.origin !== portal || event.source !== pending.window ||
        event.data?.type !== 'opstalx-calendar-result' || event.data.state !== pending.state ||
        !roomFormat.test(event.data.room || '') || !/^[A-Za-z0-9_.-]{1,2048}$/.test(event.data.jwt || '')) return
    pending.window.close()
    pending = null
    void enter(event.data.room, code, secret, event.data.jwt).catch(error => status(error.message))
  })
} else {
  host('conferenceTarget')
    .then(({id, grant}) => launchConferenceFor(id, grant))
    .catch(error => status(error.message))
}
get('audio').onclick = () => void media('audio')
get('video').onclick = () => void media('video')
get('leave').onclick = () => void leave('Konferenz verlassen.')
get('accept').onclick = async () => {
  try {
    const invitation = await respond('join')
    if (invitation) await joinPrivateRoom(invitation.code, invitation.secret)
  } catch (error) { status(error.message) }
}
get('decline').onclick = () => respond('decline').catch(error => status(error.message))
if (calendarInvite) get('device').parentElement.hidden = true
else startInbox(id => { get('device').textContent = id },
  pending => { get('incoming').hidden = !pending || Boolean(current) },
  (ready, issue) => { get('push-status').textContent = issue || (ready ? 'Für Einladungen erreichbar' : 'Einladungsdienst wird verbunden …') })
  .then(value => { respond = value })
  .catch(() => { get('push-status').textContent = 'Die Geräte-ID konnte nicht eingerichtet werden.' })
