// The task list in place of a page. Everything it knows comes from background.js.
const $ = (id) => document.getElementById(id)
const ask = (message) => chrome.runtime.sendMessage(message)
let state = null

function row(task) {
  const item = document.createElement('li')
  const label = document.createElement('label')
  const check = document.createElement('input')
  const title = document.createElement('span')
  check.type = 'checkbox'
  title.textContent = task.title
  label.append(check, title)
  if (task.late) {
    const late = document.createElement('small')
    late.className = 'late'
    late.textContent = 'Overdue'
    label.append(late)
  }
  check.addEventListener('change', () => {
    check.disabled = true
    if (state.focus.hardcore && state.focus.tasks.includes(task))
      title.textContent = `Looking at what you did for “${task.title}”…`
    ask({ do: 'done', task: task.id })
  })
  item.append(label)
  return item
}

function timeLeft(until) {
  if (!until) return ''
  const minutes = Math.max(0, Math.round((new Date(until) - Date.now()) / 60_000))
  return minutes === 1 ? '1 minute left' : `${minutes} minutes left`
}

function why(cover) {
  if (!cover) return ''
  const what =
    cover.why && cover.why !== 'You said so'
      ? cover.why
      : cover.title || new URL(cover.url).hostname
  return `${what} can wait.`
}

function draw() {
  const { focus, cover } = state
  $('why').textContent = focus.on ? why(cover) : ''
  $('now').textContent = focus.on ? (focus.tasks[0]?.title ?? 'All done') : 'Session over'
  $('left').textContent = focus.on ? timeLeft(focus.until) : 'Everything is open again.'
  $('tasks').replaceChildren(...(focus.on ? focus.tasks.map(row) : []))
  $('others').replaceChildren(...(focus.on ? focus.others.map(row) : []))
  $('more').hidden = !focus.on || focus.others.length === 0
  $('back').textContent = focus.on ? 'It’s for the task' : 'Bring the page back'
  $('back').hidden = !cover
  $('always').hidden = !cover || !focus.on || focus.hardcore
  $('end').hidden = !focus.on
  $('end').disabled = focus.hardcore
  $('end').textContent = focus.hardcore ? 'Locked until it’s done or time is up' : 'End session'
}

async function back(wholeSite) {
  const url = await ask({ do: 'back', wholeSite })
  if (!url) return
  // Going back keeps his place on the page. From here, because the browser's own Back may skip a page he never
  // clicked in.
  if (history.length > 1) history.back()
  else location.replace(url)
}

$('back').addEventListener('click', () => back(false))
$('always').addEventListener('click', () => back(true))
$('end').addEventListener('click', () => ask({ do: 'end' }))
chrome.runtime.onMessage.addListener((message) => {
  if (!message.focus || !state) return
  state.focus = message.focus
  draw()
})

async function load() {
  state = await ask({ do: 'state' })
  if (state) draw()
}

load()
window.addEventListener('pageshow', (event) => event.persisted && load())
setInterval(
  () => state && ($('left').textContent = state.focus.on ? timeLeft(state.focus.until) : ''),
  15_000,
)
