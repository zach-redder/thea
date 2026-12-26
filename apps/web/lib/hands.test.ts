import assert from 'node:assert/strict'
import { test } from 'node:test'

import { closes, Grip, reach, readHand, sameHands, Steady, type Mark } from './hands.ts'

/** A made-up hand: wrist below, knuckles above, thumb and forefinger this far apart. */
function hand(apart: number, x = 0.5, y = 0.5): Mark[] {
  const marks: Mark[] = Array.from({ length: 21 }, () => ({ x, y }))
  marks[0] = { x, y: y + 0.3 }
  marks[9] = { x, y: y + 0.1 }
  marks[4] = { x: x - apart / 2, y }
  marks[8] = { x: x + apart / 2, y }
  return marks
}

test('a hand is where thumb and forefinger meet, seen as in a mirror', () => {
  const { at } = readHand(hand(0.1, 0.2, 0.4), 4 / 3)
  assert.ok(Math.abs(at.x - 0.8) < 1e-9 && Math.abs(at.y - 0.4) < 1e-9)
})

test('how far it is open does not depend on how far away it is', () => {
  const near = readHand(hand(0.1), 1).open
  const far = readHand(
    hand(0.1).map((m) => ({ x: m.x / 2, y: m.y / 2 })),
    1,
  ).open
  assert.ok(Math.abs(near - far) < 1e-9)
})

test('fingers that tremble at the edge do not let go', () => {
  assert.equal(closes(false, 0.4), false)
  assert.equal(closes(false, 0.2), true)
  assert.equal(closes(true, 0.4), true)
  assert.equal(closes(true, 0.7), false)
})

test('the corners can be reached without leaving the picture', () => {
  const all = { left: 0, top: 0, width: 4480, height: 1440 }
  assert.deepEqual(reach({ x: 0.05, y: 0.05 }, all), { x: 0, y: 0 })
  assert.deepEqual(reach({ x: 0.95, y: 0.95 }, all), { x: 4480, y: 1440 })
  assert.ok(Math.abs(reach({ x: 0.5, y: 0.5 }, all).x - 2240) < 1)
})

test('a still hand stands still and a fast one is followed', () => {
  const steady = new Steady()
  let last = { x: 0, y: 0 }
  for (let i = 0; i < 60; i++) last = steady.next({ x: 500 + (i % 2 ? 6 : -6), y: 300 }, i * 33)
  assert.ok(Math.abs(last.x - 500) < 2, `${last.x}`)
  for (let i = 60; i < 72; i++) last = steady.next({ x: 500 + (i - 59) * 120, y: 300 }, i * 33)
  assert.ok(1940 - last.x < 200, `${last.x}`)
})

test('two hands stay who they are, whatever order they are found in', () => {
  const [left, right] = [
    { x: 0.2, y: 0.5 },
    { x: 0.8, y: 0.5 },
  ]
  assert.deepEqual(sameHands([left, right], [right, left]), [1, 0])
  assert.deepEqual(sameHands([left, right], [{ x: 0.75, y: 0.5 }]), [1])
  assert.deepEqual(sameHands([null, right], [{ x: 0.7, y: 0.5 }, left]), [1, 0])
  assert.deepEqual(sameHands([null, null], [left]), [0])
})

test('one hand moves it, two hands pull it larger, and letting one go changes nothing', () => {
  const grip = new Grip({ left: 100, top: 100, width: 200, height: 100 }, [{ x: 150, y: 150 }])
  assert.deepEqual(grip.move([{ x: 250, y: 160 }]), {
    left: 200,
    top: 110,
    width: 200,
    height: 100,
  })
  const pair = [
    { x: 250, y: 160 },
    { x: 350, y: 160 },
  ]
  assert.deepEqual(grip.move(pair), grip.area)
  const larger = grip.move([
    { x: 200, y: 160 },
    { x: 400, y: 160 },
  ])
  assert.deepEqual(larger, { left: 100, top: 60, width: 400, height: 200 })
  assert.deepEqual(grip.move([{ x: 400, y: 160 }]), larger)
})
