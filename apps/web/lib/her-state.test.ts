import assert from 'node:assert/strict'
import { test } from 'node:test'

import { herState, type Signals } from './her-state.ts'

const FINE: Signals = {
  reachable: true,
  mode: 'active',
  recording: false,
  down: [],
  microphone: null,
}

test('is the mode when everything works', () => {
  assert.equal(herState(FINE)?.state, 'active')
  assert.equal(herState(FINE)?.label, 'Awake')
  for (const mode of ['asleep', 'private', 'off'] as const)
    assert.equal(herState({ ...FINE, mode })?.state, mode)
})

test('says crashed, and why, whatever the mode', () => {
  assert.equal(herState({ ...FINE, reachable: false, mode: null })?.state, 'crashed')
  const down = herState({ ...FINE, mode: 'asleep', down: ['postgres'] })
  assert.equal(down?.state, 'crashed')
  assert.match(down?.detail ?? '', /database/)
  const deaf = herState({ ...FINE, microphone: 'No microphone.' })
  assert.equal(deaf?.state, 'crashed')
  assert.equal(deaf?.detail, 'No microphone.')
})

test('does not miss a microphone she closed herself', () => {
  assert.equal(herState({ ...FINE, mode: 'off', microphone: 'Closed.' })?.state, 'off')
})

test('always shows that a transcript is running', () => {
  for (const mode of ['active', 'asleep', 'private'] as const) {
    const state = herState({ ...FINE, recording: true, mode })
    assert.equal(state?.recording, true)
    assert.match(state?.label ?? '', /writing/i)
  }
})

test('knows nothing before the first answer', () => {
  assert.equal(herState(null), null)
})
