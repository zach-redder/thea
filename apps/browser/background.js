// THEA in the browser (docs/focus.md). Mirrors packages/thea-contracts/src/thea_contracts/browser.py.
//
// It dials out to the agent on this PC. Only while a focus session is on does it say which page is in front, and all
// it ever does to a page is put the task list in its place. It reads one only when asked. The agent decides; this only carries it out.

const AGENT = 'ws://127.0.0.1:8000/api/v1/browser'
const HERE = chrome.runtime.getURL('')
const PAGE = chrome.runtime.getURL('focus.html')
const PAIRS = ['http://localhost:3000', 'http://127.0.0.1:3000']
const OFF = { on: false, tasks: [], others: [], until: null }
const KEEP_ALIVE_MS = 20_000 // a service worker sleeps after 30 s without a word

let socket = null
let ready = false
let pinging = null
let said = '' // the page last told, so the same one isn't told twice

// --- the connection

async function connect() {
  if (socket) return
  const { token } = await chrome.storage.local.get('token')
  if (!token || socket) return
  const mine = new WebSocket(AGENT)
  socket = mine
  mine.onopen = () => mine.send(JSON.stringify({ type: 'auth', token }))
  mine.onmessage = (event) => heard(JSON.parse(event.data)).catch(() => {})
  mine.onclose = async (event) => {
    if (socket !== mine) return
    socket = null
    ready = false
    clearInterval(pinging)
    if (event.code === 1008) await chrome.storage.local.remove('token') // not hers any more
    await set(OFF) // nobody to judge: leave everything alone
  }
}

function send(message) {
  if (ready && socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message))
}

async function heard(message) {
  if (message.type === 'ready') {
    ready = true
    pinging = setInterval(
      () => socket?.readyState === WebSocket.OPEN && socket.send('ping'),
      KEEP_ALIVE_MS,
    )
  } else if (message.kind === 'browser_focus') {
    await set(message)
    said = ''
    await report()
  } else if (message.kind === 'browser_cover') {
    await cover(message)
  } else if (message.kind === 'browser_open') {
    await open(message.urls)
  } else if (message.kind === 'browser_read') {
    send({ kind: 'browser_text', asked: message.id, ...(await read()) })
  }
}

async function set({ on, tasks, others, until, hardcore }) {
  const focus = { on, tasks, others, until, hardcore: Boolean(hardcore) }
  await chrome.storage.session.set({ focus })
  chrome.runtime.sendMessage({ focus }).catch(() => {}) // no page is open to hear it
}

async function current() {
  const { focus } = await chrome.storage.session.get('focus')
  return focus ?? OFF
}

// --- the page in front

async function inFront() {
  const window = await chrome.windows.getLastFocused({ populate: true }).catch(() => null)
  if (!window?.focused || window.incognito) return null
  const tab = window.tabs?.find((t) => t.active)
  return tab?.url && !tab.url.startsWith(HERE) ? tab : null
}

async function report() {
  if (!(await current()).on) return
  const tab = await inFront()
  const page = tab
    ? { tab: tab.id, url: tab.url.slice(0, 4000), title: (tab.title ?? '').slice(0, 500) }
    : { tab: 0, url: '', title: '' }
  const now = JSON.stringify(page)
  if (now === said) return
  said = now
  send({ kind: 'browser_page', ...page })
}

/** What the page in front says, when she asks. Never one that wants a password. */
async function read() {
  const tab = await inFront()
  if (!tab) return {}
  const text = () =>
    document.querySelector('input[type=password]')
      ? ''
      : (document.querySelector('main, article, [role=main]') ?? document.body).innerText
  const [found] = await chrome.scripting
    .executeScript({ target: { tabId: tab.id }, func: text })
    .catch(() => [])
  return {
    url: tab.url.slice(0, 4000),
    title: (tab.title ?? '').slice(0, 500),
    text: (found?.result ?? '').slice(0, 20_000),
  }
}

// --- the task list in place of a page

const slot = (tab) => `cover:${tab}`

async function covered(tab) {
  return (await chrome.storage.session.get(slot(tab)))[slot(tab)]
}

async function cover({ tab, url, title, why }) {
  const there = await chrome.tabs.get(tab).catch(() => null) // tabs are numbered per browser
  if (there?.url?.slice(0, 4000) !== url) return
  await chrome.storage.session.set({ [slot(tab)]: { url: there.url, title, why, shown: false } })
  await chrome.tabs.update(tab, { url: PAGE })
}

/** Going back to a page she covered says it's fine. */
async function moved(tab, url) {
  const was = await covered(tab)
  if (!was) return
  if (url === PAGE) {
    await chrome.storage.session.set({ [slot(tab)]: { ...was, shown: true } })
  } else if (was.shown) {
    await chrome.storage.session.remove(slot(tab))
    if (url === was.url)
      send({ kind: 'browser_fine', url: was.url, title: was.title, whole_site: false })
  }
}

/** The page he wants back, now that it's allowed. The task list itself goes back to it. */
async function bringBack(tab, wholeSite) {
  const was = await covered(tab)
  if (!was) return null
  await chrome.storage.session.remove(slot(tab))
  if ((await current()).on) {
    send({ kind: 'browser_fine', url: was.url, title: was.title, whole_site: wholeSite })
  }
  return was.url
}

/** What the task needs, the first in front. What's open already stays where it is. */
async function open(urls) {
  const tabs = (await chrome.tabs.query({ windowType: 'normal' })).filter((t) => !t.incognito)
  const window = await chrome.windows.getLastFocused({ windowTypes: ['normal'] }).catch(() => null)
  let first = null
  for (const url of urls) {
    const there =
      tabs.find((t) => t.url === url) ??
      (window && !window.incognito
        ? await chrome.tabs.create({ url, active: false, windowId: window.id })
        : (await chrome.windows.create({ url })).tabs[0])
    first ??= there
  }
  await chrome.tabs.update(first.id, { active: true })
  await chrome.windows.update(first.windowId, { focused: true })
}

// --- what the pages of the extension, and THEA's own page, ask

async function answer(message, sender) {
  if (message.do === 'pair') {
    if (!PAIRS.includes(sender.origin) && !sender.url?.startsWith(HERE)) return null
    const { token } = await chrome.storage.local.get('token')
    if (token !== message.token) {
      await chrome.storage.local.set({ token: message.token })
      const old = socket
      socket = null
      ready = false
      clearInterval(pinging)
      old?.close()
    }
    await connect()
    return true
  }
  if (!sender.url?.startsWith(HERE)) return null
  switch (message.do) {
    case 'state': {
      await connect()
      const { token } = await chrome.storage.local.get('token')
      return {
        paired: Boolean(token),
        connected: ready,
        focus: await current(),
        cover: sender.tab ? ((await covered(sender.tab.id)) ?? null) : null,
      }
    }
    case 'done':
      return send({ kind: 'browser_done', task_id: message.task })
    case 'end':
      return send({ kind: 'browser_end' })
    case 'back':
      return sender.tab ? bringBack(sender.tab.id, Boolean(message.wholeSite)) : null
  }
  return null
}

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  answer(message, sender).then(
    (value) => reply(value ?? null),
    () => reply(null),
  )
  return true
})

// --- what wakes it up

chrome.storage.local.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' }) // the token isn't for pages
chrome.alarms.create('connect', { periodInMinutes: 0.5 })
chrome.alarms.onAlarm.addListener(connect)
chrome.runtime.onStartup.addListener(connect)
chrome.runtime.onInstalled.addListener(connect)
chrome.tabs.onActivated.addListener(report)
chrome.windows.onFocusChanged.addListener(report)
chrome.tabs.onUpdated.addListener(async (tab, change) => {
  if (change.url) await moved(tab, change.url) // before the report: a yes comes ahead of the page it's for
  if (change.url || change.title) await report()
})
chrome.tabs.onRemoved.addListener((tab) => chrome.storage.session.remove(slot(tab)))
connect()
