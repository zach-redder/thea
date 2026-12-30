const { invoke } = window.__TAURI__.core
const at = (id) => document.getElementById(id)
let listening = null // the action whose new keys are being pressed

const HELD = ['Control', 'Alt', 'AltGraph', 'Shift', 'Meta']

/** "Ctrl+Alt+KeyM", the way the app reads it. */
const pressed = (e) =>
  [e.ctrlKey && 'Ctrl', e.altKey && 'Alt', e.shiftKey && 'Shift', e.metaKey && 'Super', !HELD.includes(e.key) && e.code]
    .filter(Boolean)
    .join('+')

const NAMES = { Super: 'Win', Backspace: '⌫', Backquote: '`', Minus: '-', Equal: '=', Comma: ',', Period: '.', Slash: '/' }
const readable = (part) => NAMES[part] ?? part.replace(/^(Key|Digit|Arrow)(?=.)/, '')

function caps(keys, into) {
  into.replaceChildren(
    ...keys.split('+').filter(Boolean).map((part) => {
      const cap = document.createElement('kbd')
      cap.textContent = readable(part)
      return cap
    }),
  )
}

function draw({ keys, wheel }) {
  listening = null
  at('wheel').checked = wheel
  at('keys').replaceChildren(
    ...keys.map(({ action, label, keys, problem }) => {
      const row = document.createElement('li')
      const name = document.createElement('span')
      name.textContent = label
      if (problem) {
        const why = document.createElement('small')
        why.className = 'bad'
        why.textContent = problem
        name.append(why)
      }
      const button = document.createElement('button')
      button.type = 'button'
      button.dataset.action = action
      button.setAttribute('aria-label', `${label}: ${keys || 'no keys'}. Change`)
      if (keys) caps(keys, button)
      else button.textContent = 'None'
      button.addEventListener('click', () => listen(action, button))
      const reset = document.createElement('button')
      reset.type = 'button'
      reset.className = 'small'
      reset.textContent = 'Reset'
      reset.setAttribute('aria-label', `Reset ${label}`)
      reset.addEventListener('click', () => save(action, null))
      row.append(name, button, reset)
      return row
    }),
  )
}

const load = async () => draw(await invoke('load_keys'))

async function listen(action, button) {
  if (listening) await load()
  const now = document.querySelector(`[data-action="${action}"]`) ?? button
  listening = action
  now.classList.add('listening')
  now.textContent = 'Press the keys'
  at('problem').textContent = 'Esc keeps the old ones, Delete leaves it without keys.'
  await invoke('listen_for_keys')
  now.focus()
}

async function save(action, keys) {
  at('problem').textContent = ''
  try {
    draw(await invoke('save_key', { action, keys }))
    document.querySelector(`[data-action="${action}"]`)?.focus()
  } catch (problem) {
    await load()
    at('problem').textContent = String(problem)
  }
}

window.addEventListener(
  'keydown',
  (e) => {
    if (!listening) return
    e.preventDefault()
    e.stopPropagation()
    const held = e.ctrlKey || e.altKey || e.metaKey || e.shiftKey
    if (e.key === 'Escape' && !held) {
      at('problem').textContent = ''
      return void load()
    }
    if (e.key === 'Delete' && !held) return void save(listening, '')
    if (HELD.includes(e.key)) {
      const button = document.querySelector('.listening')
      if (button) caps(pressed(e), button)
      return
    }
    void save(listening, pressed(e))
  },
  true,
)
window.addEventListener('blur', () => listening && load())
at('wheel').addEventListener('change', (e) => {
  invoke('save_wheel', { on: e.target.checked }).catch((problem) => {
    e.target.checked = !e.target.checked
    at('problem').textContent = String(problem)
  })
})
void load()
