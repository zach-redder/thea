import assert from 'node:assert/strict'
import { test } from 'node:test'

import type { LifeMoment } from './api-client.ts'
import { onClock, parts, span } from './life.ts'

const moment = (kind: string, text: string, more: Partial<LifeMoment> = {}): LifeMoment => ({
  kind,
  text,
  at: null,
  minutes: null,
  conversationId: null,
  ...more,
})

test('a day is told in the same order every time, whatever happened first', () => {
  const day = parts([
    moment('talk', 'Planned the trip.'),
    moment('habit', 'Read'),
    moment('github', 'Merged a fix'),
    moment('task', 'Write the intro'),
    moment('memory', 'Moved house'),
    moment('focus', 'Write the intro', { minutes: 50 }),
    moment('focus', 'Mail', { minutes: 25 }),
    moment('something new', 'x'),
  ])
  assert.deepEqual(
    day.map((p) => [p.title, p.moments.length]),
    [
      ['Happened', 3],
      ['Finished', 1],
      ['Focused for 1 h 15 min', 2],
      ['Habits kept', 1],
      ['Talked with THEA', 1],
    ],
  )
})

test('time is said in hours and minutes', () => {
  assert.deepEqual([45, 60, 75].map(span), ['45 min', '1 h', '1 h 15 min'])
})

test('what has a time has a place on the clock, and a session its length', () => {
  const at = new Date(2027, 0, 1, 18, 0).toISOString()
  const late = new Date(2027, 0, 1, 23, 0).toISOString()
  assert.deepEqual(
    onClock([
      moment('focus', 'Mail', { at, minutes: 72 }),
      moment('habit', 'Read'),
      moment('focus', 'Late', { at: late, minutes: 600 }),
    ]).map((m) => [m.moment.text, m.left, Math.round(m.width * 10) / 10]),
    [
      ['Mail', 75, 5],
      ['Late', (23 / 24) * 100, 4.2],
    ],
  )
})
