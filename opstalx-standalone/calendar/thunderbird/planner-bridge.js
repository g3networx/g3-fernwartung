window.addEventListener('message', event => {
  if (event.source !== window || event.origin !== location.origin || event.data?.type !== 'opstalx-calendar-result') return
  browser.runtime.sendMessage(event.data).catch(() => {})
})
