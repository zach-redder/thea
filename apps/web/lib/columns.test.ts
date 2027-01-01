import assert from 'node:assert/strict'
import { test } from 'node:test'

import { deal } from './columns.ts'

test('each goes under the shortest column, in order, so none stays far behind', () => {
  assert.deepEqual(deal([5, 1, 1, 1], 2), [[0], [1, 2, 3]])
  assert.deepEqual(deal([1, 1, 1, 1], 2), [
    [0, 2],
    [1, 3],
  ])
})

test('one column keeps the order, and there is always a column', () => {
  assert.deepEqual(deal([3, 1, 2], 1), [[0, 1, 2]])
  assert.deepEqual(deal([3], 3), [[0], [], []])
})
