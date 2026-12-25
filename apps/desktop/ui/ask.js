const { invoke } = window.__TAURI__.core
const at = (id) => document.getElementById(id)
const HOLD_MS = 700 // a click already on its way when this appeared can't be a yes
let current = null
let timer = 0

function draw(question) {
  clearInterval(timer)
  current = question
  at('yes').disabled = true
  at('title').textContent = question?.title ?? ''
  at('detail').textContent = question?.detail ?? ''
  at('detail').scrollTop = 0
  at('left').textContent = ''
}

async function show() {
  draw(await invoke('pending'))
  if (!current) return
  const { id } = current
  let left = current.seconds
  const count = () => (at('left').textContent = `No answer means no. ${left}s`)
  count()
  timer = setInterval(() => {
    left = Math.max(0, left - 1)
    count()
  }, 1000)
  setTimeout(() => {
    if (current?.id === id) at('yes').disabled = false
  }, HOLD_MS)
}

function answer(yes) {
  if (!current) return
  const { id } = current
  draw(null) // so the next question never appears under this one's words
  invoke('decide', { id, yes })
}

at('no').addEventListener('click', () => answer(false))
at('yes').addEventListener('click', () => answer(true))
addEventListener('keydown', (e) => e.key === 'Escape' && answer(false))
window.__TAURI__.event.listen('question', show)
show()
