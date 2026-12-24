import assert from 'node:assert/strict'
import { test } from 'node:test'

import { VoiceGate } from './voice-gate.ts'

/** Feeds a list of [level, milliseconds] and returns what happened and when. */
function run(parts: [number, number][]) {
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
