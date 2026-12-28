import assert from 'node:assert/strict'
import { test } from 'node:test'

import { fly, launch, rests, thrown, type Flight } from './flight.ts'
import type { Screen } from './hologram.ts'

const MAIN: Screen = { left: 0, top: 0, width: 2560, height: 1400, main: true }
const SIDE: Screen = { left: 2560, top: 174, width: 1920, height: 1040, main: false }
const SIZE = { width: 300, height: 200 }

function land(flight: Flight, screens = [MAIN]) {
  let ms = 0
  const seen = [flight]
  while (!flight.over && ms < 10_000) {
    flight = fly(flight, SIZE, screens, 16)
    seen.push(flight)
    ms += 16
  }
  return { end: flight, seen, ms }
}

test('something thrown slows down and comes to rest', () => {
  const { end, ms } = land(launch({ x: 400, y: 400 }, { x: 1, y: 0 }, SIZE, [MAIN]))
  assert.ok(end.at.x > 600 && end.at.x < 900 && end.at.y === 400)
  assert.equal(end.over, 'lies')
  assert.ok(ms < 3000)
})

test('it bounces off the edge and stays in sight', () => {
  const { end, seen } = land(launch({ x: 1900, y: 400 }, { x: 1.4, y: 0 }, SIZE, [MAIN]))
  const farthest = Math.max(...seen.map((f) => f.at.x))
  assert.ok(farthest + SIZE.width <= 2560 + 1)
  assert.ok(end.at.x < farthest - 5, 'it came back a little')
  assert.equal(end.over, 'lies')
})

test('thrown hard it leaves the screens, and is gone once it is out of sight', () => {
  const { end } = land(launch({ x: 1900, y: 400 }, { x: 5, y: 0 }, SIZE, [MAIN]))
  assert.equal(end.over, 'gone')
  assert.ok(end.at.x >= 2560)
})

test('another screen is not an edge', () => {
  const { end } = land(launch({ x: 2000, y: 400 }, { x: 2.5, y: 0 }, SIZE, [MAIN, SIDE]), [
    MAIN,
    SIDE,
  ])
  assert.ok(end.at.x > 2560 && end.over === 'lies')
})

test('put down half outside, it stays where it was put', () => {
  const { end } = land(launch({ x: 2400, y: 400 }, { x: 0, y: 0 }, SIZE, [MAIN]))
  assert.deepEqual(end.at, { x: 2400, y: 400 })
})

test('where it will rest is where it comes to rest', () => {
  const flight = launch({ x: 1900, y: 400 }, { x: 1.4, y: 0.3 }, SIZE, [MAIN])
  assert.deepEqual(rests(flight, SIZE, [MAIN]), land(flight).end)
})

test('a throw counts even if the hand slowed down while it opened', () => {
  const path = Array.from({ length: 12 }, (_, i): [number, { x: number; y: number }] => [
    i * 16,
    { x: i < 8 ? i * 40 : 280 + (i - 7) * 5, y: 0 },
  ])
  assert.ok(thrown(path, 11 * 16).x > 1.5)
  // Held still first: put down.
  assert.equal(thrown([...path, [600, { x: 300, y: 0 }]], 600).x, 0)
})
