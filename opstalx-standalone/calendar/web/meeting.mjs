const guestLink = /https?:\/\/[^\s"'<>]+\/__opstalx_app__\/index\.html#calendar=\d{10}\.[A-Za-z0-9_-]{43}/g

export function hasGuestLink(body, talx) {
  return Array.from(body.matchAll(guestLink)).some(([candidate]) => validLink(candidate, talx))
}

export function validLink(value, talx) {
  if (typeof value !== 'string') return false
  try {
    const url = new URL(value)
    return url.origin === talx && url.pathname === '/__opstalx_app__/index.html' && !url.search &&
      !url.username && !url.password && /^#calendar=\d{10}\.[A-Za-z0-9_-]{43}$/.test(url.hash)
  } catch {
    return false
  }
}

export function plannerUrl(origin, mode, start, end) {
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || end <= start) {
    throw new Error('Wählen Sie einen Termin mit Start- und Endzeit.')
  }
  const state = crypto.randomUUID().replaceAll('-', '')
  const url = new URL('/opstalx/calendar/planner', origin)
  url.search = new URLSearchParams({mode, state, request_id:state, start, end})
  return {url, state}
}
