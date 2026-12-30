import assert from 'node:assert/strict'
import { test } from 'node:test'

import { echoes, patience, VoiceGate } from './voice-gate.ts'

/** Feeds a list of [level, milliseconds] and returns when speech started and ended. */
function run(parts: [number, number][]) {
  return everything(parts).filter(([event]) => event === 'start' || event === 'end')
}

function everything(parts: [number, number][]) {
  const gate = new VoiceGate()
  const seen: [string, number][] = []
  let now = 0
  for (const [level, ms] of parts) {
    for (const end = now + ms; now < end; now += 50) {
      const event = gate.push(level, now)
      if (event) seen.push([event, now])
    }
  }
  return seen
}

test('hears speech start, and end once it has gone quiet', () => {
  const [start, end, ...rest] = run([
    [0.002, 500],
    [0.1, 1000],
    [0.002, 2000],
  ])
  assert.equal(start[0], 'start')
  assert.ok(start[1] >= 600 && start[1] <= 700)
  assert.equal(end[0], 'end')
  assert.ok(end[1] >= 2200 && end[1] <= 2450)
  assert.deepEqual(rest, [])
})

test('a click or a bump is not speech', () => {
  assert.deepEqual(
    run([
      [0.002, 500],
      [0.4, 50],
      [0.002, 1000],
    ]),
    [],
  )
})

test('a pause for breath does not end the sentence', () => {
  const events = run([
    [0.002, 300],
    [0.1, 600],
    [0.002, 500],
    [0.1, 600],
    [0.002, 1500],
  ])
  assert.deepEqual(
    events.map(([e]) => e),
    ['start', 'end'],
  )
  assert.ok(events[1][1] > 2000)
})

test('a steady fan is background, and speech over it still counts', () => {
  const events = run([
    [0.012, 4000],
    [0.09, 400],
  ])
  assert.equal(events.length, 1)
  assert.ok(events[0][1] >= 4000)
})

test('a loud room from the first moment is background too', () => {
  const events = run([
    [0.03, 3000],
    [0.2, 400],
  ])
  assert.equal(events.length, 1)
  assert.ok(events[0][1] >= 3000)
})

test('her own chime as listening starts is not speech', () => {
  assert.deepEqual(
    run([
      [0.05, 200],
      [0.002, 1500],
    ]),
    [],
  )
})

test('noise that never stops still ends', () => {
  const events = run([
    [0.002, 500],
    [0.1, 60_000],
  ])
  assert.deepEqual(
    events.slice(0, 2).map(([e]) => e),
    ['start', 'end'],
  )
  assert.ok(events[1][1] <= 31_000)
})

test('a microphone that turns itself up in the pause still hears the end', () => {
  const events = run([
    [0.002, 500],
    [0.05, 300],
    [0.25, 1200],
    [0.03, 2000],
  ])
  assert.deepEqual(
    events.slice(0, 2).map(([e]) => e),
    ['start', 'end'],
  )
  assert.ok(events[1][1] <= 3000)
})

test('a short pause is reported at once, and so is carrying on', () => {
  const events = everything([
    [0.002, 500],
    [0.1, 600],
    [0.002, 500],
    [0.1, 600],
    [0.002, 1500],
  ])
  assert.deepEqual(
    events.map(([e]) => e),
    ['start', 'pause', 'resume', 'pause', 'end'],
  )
  const [, pause] = events
  assert.ok(pause[1] >= 1300 && pause[1] <= 1450, `paused at ${pause[1]}`)
})

test('a gap between words is not a pause', () => {
  const events = everything([
    [0.002, 500],
    [0.1, 600],
    [0.002, 150],
    [0.1, 600],
  ])
  assert.deepEqual(
    events.map(([e]) => e),
    ['start'],
  )
})

test('a finished sentence is answered sooner than one that trails off', () => {
  const end = (words: string | null) => {
    const gate = new VoiceGate()
    for (let now = 0; ; now += 50) {
      const event = gate.push(now < 500 || now >= 1500 ? 0.002 : 0.1, now)
      if (event === 'pause') gate.patience = patience(words)
      if (event === 'end') return now - 1500
    }
  }
  assert.ok(end("What's on today?") <= 700)
  assert.ok(end('play some music') >= 850 && end('play some music') <= 1050)
  for (const words of ['Can you', 'I was thinking and', 'Remind me to.', 'So, um...'])
    assert.ok(end(words) >= 1900, words)
})

test('her own voice coming back is not someone speaking', () => {
  const said = 'You have two meetings today, the first one is at ten.'
  assert.equal(echoes('two meetings today the first', said), true)
  assert.equal(echoes('wait, cancel the second one', said), false)
})
