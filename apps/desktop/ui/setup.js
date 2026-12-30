const { invoke } = window.__TAURI__.core
const at = (id) => document.getElementById(id)
let guessed = ''

// The usual pair: port 8443 beside the page (Tailscale), or 8000 on this computer.
at('web').addEventListener('input', () => {
  if (at('api').value !== guessed) return
  try {
    const url = new URL(at('web').value)
    const here = ['localhost', '127.0.0.1'].includes(url.hostname)
    guessed = here ? `http://${url.hostname}:8000` : `https://${url.hostname}:8443`
  } catch {
    guessed = ''
  }
  at('api').value = guessed
})

at('form').addEventListener('submit', async (e) => {
  e.preventDefault()
  at('problem').textContent = ''
  at('save').disabled = true
  try {
    await invoke('save_settings', { web: at('web').value, api: at('api').value, token: at('token').value })
  } catch (problem) {
    at('problem').textContent = String(problem)
  } finally {
    at('save').disabled = false
  }
})

invoke('load_settings').then((s) => {
  at('web').value = s.web
  at('api').value = s.api
  if (s.paired) at('token').placeholder = 'Leave empty to keep the one saved here'
})
