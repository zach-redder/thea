import assert from 'node:assert/strict'
import { test } from 'node:test'

import { aimed, RIM, wedge, wheelAt } from './wheel.ts'

const FROM = { x: 1000, y: 700 }
const to = (x: number, y: number) => ({ x: FROM.x + x, y: FROM.y + y })

test('the first option is straight up and the rest go round with the clock', () => {
  assert.equal(aimed(FROM, to(0, -100), 8), 0)
  assert.equal(aimed(FROM, to(80, -80), 8), 1)
  assert.equal(aimed(FROM, to(100, 0), 8), 2)
  assert.equal(aimed(FROM, to(0, 100), 8), 4)
  assert.equal(aimed(FROM, to(-100, 0), 8), 6)
  assert.equal(aimed(FROM, to(-20, -100), 8), 0) // the first one reaches to both sides of up
})

test('in the middle nothing is picked, and any distance past it counts', () => {
  assert.equal(aimed(FROM, to(6, -9), 8), null)
  assert.equal(aimed(FROM, to(0, -2000), 8), 0)
})

test('the whole wheel stays on the screen, also when it is opened in a corner', () => {
  const screen = { left: 2560, top: 174, width: 1920, height: 1040, main: false }
  const corner = wheelAt({ x: 2561, y: 1213 }, screen)
  assert.ok(corner.x - RIM >= screen.left && corner.y + RIM <= screen.top + screen.height)
  assert.deepEqual(wheelAt({ x: 3400, y: 700 }, screen), { x: 3400, y: 700 })
})

test('a piece of the ring is drawn around the middle', () => {
  const [first, second] = [wedge(0, 8, 80, 160), wedge(1, 8, 80, 160)]
  assert.match(first, /^M-?[\d.]+ -[\d.]+A160 160 0 0 1 /)
  assert.notEqual(first, second)
  assert.ok(!first.includes('NaN'))
})
