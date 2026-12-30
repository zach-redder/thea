import assert from 'node:assert/strict'
import { test } from 'node:test'

import { kindName, often } from './learned.ts'

test('how often she still says it, in words', () => {
  assert.deepEqual([1, 0.7, 0.4, 0.15].map(often), [
    'As usual',
    'A bit less',
    'Much less',
    'Hardly ever',
  ])
})

test('a kind without a name of its own is still readable', () => {
  assert.equal(kindName('long'), 'Taking a break')
  assert.equal(kindName('connect'), 'Putting two things together')
  assert.equal(kindName('new_thing'), 'New thing')
})
