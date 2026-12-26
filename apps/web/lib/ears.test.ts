import assert from 'node:assert/strict'
import { test } from 'node:test'

import { micButton, needsName, statusLine, type Ears } from './ears.ts'

const base: Ears = {
  desktop: false,
  her: 'active',
  ears: false,
  mode: 'off',
  orb: 'idle',
  hearing: false,
  activity: null,
  approvals: [],
}

test('in the desktop app the button shows the microphone in the room', () => {
  const app = { ...base, desktop: true, ears: true }
  assert.equal(micButton(app).lit, true)
  assert.equal(micButton({ ...app, ears: false }).lit, false)
  assert.equal(micButton({ ...app, her: 'off' }).lit, false)
  assert.equal(micButton({ ...app, her: 'asleep' }).lit, false)
  assert.equal(micButton({ ...app, her: 'private' }).lit, true)
})

test('elsewhere it only shows the microphone of this device', () => {
  assert.equal(micButton({ ...base, ears: true }).lit, false)
  assert.equal(micButton({ ...base, mode: 'free' }).lit, true)
})

test('the line under the orb says how she is and what a tap does', () => {
  assert.match(statusLine({ ...base, her: 'asleep' }), /^Asleep\. Tap/)
  assert.match(statusLine({ ...base, her: 'off' }), /^Off\. Tap/)
  assert.match(statusLine({ ...base, her: 'private' }), /^Private/)
  assert.equal(statusLine(base), 'Tap to talk')
  assert.match(statusLine({ ...base, desktop: true, ears: true }), /Just talk/)
  assert.equal(statusLine({ ...base, her: 'asleep', orb: 'speaking' }), 'Tap to interrupt')
  assert.equal(statusLine({ ...base, orb: 'thinking', activity: 'Looking' }), 'Looking')
})

test('it says why she waits for her name, and nothing when she does not', () => {
  const now = { listening: true, needsName: null, call: null }
  assert.equal(needsName(now), null)
  assert.match(needsName({ ...now, needsName: 'call', call: 'Discord' })!, /^Discord has your mic/)
  assert.match(needsName({ ...now, needsName: 'call' })!, /^Another app has your mic/)
  assert.match(needsName({ ...now, needsName: 'voice' })!, /know your voice/)
  assert.match(needsName({ ...now, needsName: 'setting' })!, /THEA/)
  assert.equal(needsName({ ...now, listening: false, needsName: 'voice' }), null)
})
