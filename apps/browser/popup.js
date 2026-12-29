const $ = (id) => document.getElementById(id)
const ask = (message) => chrome.runtime.sendMessage(message)

function words({ paired, connected, focus }) {
  if (!paired) return 'Not paired with THEA yet.'
  if (!connected) return 'THEA isn’t running on this PC.'
  if (!focus.on) return 'Connected. No focus session on.'
  return `In focus: ${focus.tasks.map((t) => t.title).join(', ') || 'all done'}`
}

async function draw() {
  const state = await ask({ do: 'state' })
  if (!state) return
  $('status').textContent = words(state)
  $('pair').hidden = state.paired
  $('end').hidden = !state.focus.on || Boolean(state.focus.hardcore)
}

$('pair').addEventListener('submit', async (event) => {
  event.preventDefault()
  await ask({ do: 'pair', token: $('token').value.trim() })
  setTimeout(draw, 500)
})
$('open').addEventListener('click', () =>
  chrome.tabs.create({ url: 'http://localhost:3000/tasks' }),
)
$('end').addEventListener('click', () => ask({ do: 'end' }))
chrome.runtime.onMessage.addListener((message) => {
  if (message.focus) draw()
})
draw()
setTimeout(draw, 700) // it may just be connecting
