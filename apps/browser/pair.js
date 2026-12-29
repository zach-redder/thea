// Runs on THEA's own page on this PC only: once that's paired, so is the browser.
function pair() {
  const token = window.localStorage.getItem('thea.api_token')
  if (token) chrome.runtime.sendMessage({ do: 'pair', token }).catch(() => {})
}

pair()
window.addEventListener('thea:token', pair)
