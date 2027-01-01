import assert from 'node:assert/strict'
import { test } from 'node:test'

import { move, typed } from './select.ts'

const LABELS = ['Today', 'Tomorrow', 'On a day', 'Every day']

test('arrows move one and stop at the ends, Home and End jump', () => {
  assert.equal(move('ArrowDown', 0, 4), 1)
  assert.equal(move('ArrowDown', 3, 4), 3)
  assert.equal(move('ArrowUp', 0, 4), 0)
  assert.equal(move('Home', 2, 4), 0)
  assert.equal(move('End', 1, 4), 3)
  assert.equal(move('a', 1, 4), null)
})

test('typing goes to what begins with it; the same letter again goes on to the next', () => {
  assert.equal(typed('to', 2, LABELS), 0)
  assert.equal(typed('tom', 0, LABELS), 1)
  assert.equal(typed('t', 0, LABELS), 1)
  assert.equal(typed('tt', 1, LABELS), 0)
  assert.equal(typed('x', 1, LABELS), null)
})
