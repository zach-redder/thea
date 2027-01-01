import assert from 'node:assert/strict'
import { test } from 'node:test'

import { addDays, addMonths, monthDays } from './calendar.ts'

test('a month is whole weeks from Monday, with the days around it', () => {
  const days = monthDays('2027-01-15')
  assert.equal(days.length % 7, 0)
  assert.equal(days[0], '2026-12-28')
  assert.equal(days.at(-1), '2027-01-31')
  assert.ok(days.includes('2027-01-01'))
})

test('moves over the ends of months and years, and the clocks changing', () => {
  assert.equal(addDays('2026-12-31', 1), '2027-01-01')
  assert.equal(addDays('2027-03-14', 1), '2027-03-15')
  assert.equal(addDays('2027-01-01', -1), '2026-12-31')
  assert.equal(addMonths('2027-01-31', 1), '2027-02-28')
  assert.equal(addMonths('2027-01-05', -1), '2026-12-05')
})
