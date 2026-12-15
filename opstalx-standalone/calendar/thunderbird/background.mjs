import {plannerUrl, validLink} from './meeting.mjs'

const portal = 'https://linx.g3nx.net'
const talx = 'https://talx.opslinx.de'
const pending = new Map()

browser.opstalxCalendar.onSchedule.addListener(async (id, start, end) => {
  try {
    const {url, state} = plannerUrl(portal, 'thunderbird', start, end)
    const tab = await browser.tabs.create({url:url.href})
    pending.set(tab.id, {id, state})
  } catch (error) {
    await browser.opstalxCalendar.finish(id, '', error.message)
  }
})

browser.runtime.onMessage.addListener(async (data, sender) => {
  const tab = sender.tab?.id
  const request = pending.get(tab)
  if (!request || !sender.url || data?.type !== 'opstalx-calendar-result' || data.state !== request.state) return
  const source = new URL(sender.url)
  if (source.origin !== portal || source.pathname !== '/opstalx/calendar/planner' || !validLink(data.url, talx)) return
  pending.delete(tab)
  await browser.opstalxCalendar.finish(request.id, data.url, '')
  await browser.tabs.remove(tab)
})

browser.tabs.onRemoved.addListener(async id => {
  const request = pending.get(id)
  if (!request) return
  pending.delete(id)
  await browser.opstalxCalendar.finish(request.id, '', 'Konferenzplanung abgebrochen.')
})
