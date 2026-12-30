import assert from 'node:assert/strict'
import { test } from 'node:test'

import { told } from './telling.ts'

test('a row lights up when she gets to it', () => {
  for (const [row, sentence] of [
    ['Dentist', 'The dentist is at ten.'],
    ['Meeting with Sam', 'Then you’re meeting Sam at noon.'],
    ['Gym', 'After that, the gym.'],
    ['Quarterly budget review with the finance team', 'Then the budget review.'],
    ['Rent $900', 'Rent is due.'],
  ])
    assert.ok(told(row, sentence), row)
})

test('and not for words that only look alike', () => {
  for (const [row, sentence] of [
    ['Rent', 'That’s the current plan.'],
    ['Team sync', 'Your team did well.'],
    ['With the', 'With the others.'],
    ['', 'Anything.'],
  ])
    assert.ok(!told(row, sentence), row)
})
