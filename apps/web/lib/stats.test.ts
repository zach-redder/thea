import assert from 'node:assert/strict'
import { test } from 'node:test'

import type { StatSeries } from './api-client.ts'
import { change, first, scaleFor, sorted, ticks, toggled, weekly } from './stats.ts'

const series = (over: Partial<StatSeries>): StatSeries => ({
  area: 'body',
  name: 'x',
  label: 'X',
  unit: null,
  how: 'average',
  value: 10,
  previous: null,
  points: [
    { day: '2027-01-01', value: 5 },
    { day: '2027-01-02', value: null },
    { day: '2027-01-03', value: 15 },
  ],
  ...over,
})

test('what shares a unit shares a real scale from zero', () => {
  const scale = scaleFor([series({ unit: 'h' }), series({ unit: 'h', name: 'y' })])
  assert.equal(scale.kind, 'real')
  assert.equal(scale.unit, 'h')
  assert.equal(scale.at(series({ unit: 'h' }), 15), 15)
  assert.ok(scale.top >= 15)
})

test('measures without a unit are not the same thing just because of that', () => {
  assert.equal(scaleFor([series({ name: 'steps' }), series({ name: 'weight' })]).kind, 'usual')
  assert.equal(scaleFor([series({ name: 'steps' })]).kind, 'real')
})

test('different units are drawn against what is usual for each, never on two axes', () => {
  const sleep = series({ unit: 'h' })
  const scale = scaleFor([sleep, series({ unit: 'min' })])
  assert.equal(scale.kind, 'usual')
  assert.equal(scale.at(sleep, 10), 100) // its own average of 5 and 15
  assert.equal(scale.at(sleep, 15), 150)
})

test('a measure that was zero all along lies at zero', () => {
  const none = series({ unit: 'mi', points: [{ day: '2027-01-01', value: 0 }] })
  const scale = scaleFor([none, series({ unit: 'h' })])
  assert.equal(scale.at(none, 0), 0)
  assert.ok(Number.isFinite(scale.top) && scale.top > 0)
})

test('how much it changed, when there is something to compare with', () => {
  assert.equal(change(series({ value: 12, previous: 10 })), 20)
  assert.equal(change(series({ value: 12, previous: null })), null)
  assert.equal(change(series({ value: 12, previous: 0 })), null)
})

test('sorted by what moved most either way, by name, or as they came', () => {
  const all = [
    series({ name: 'a', label: 'Steps', value: 11, previous: 10 }),
    series({ name: 'b', label: 'Weight', value: 5, previous: 10 }),
    series({ name: 'c', label: 'Runs', previous: null }),
  ]
  const names = (by: 'area' | 'change' | 'name') => sorted(all, by).map((s) => s.name)
  assert.deepEqual(names('area'), ['a', 'b', 'c'])
  assert.deepEqual(names('change'), ['b', 'a', 'c'])
  assert.deepEqual(names('name'), ['c', 'a', 'b'])
})

test('a measure keeps its colour while others come and go, and a full chart lets the oldest go', () => {
  let on = toggled({}, 'sleep')
  on = toggled(on, 'steps')
  assert.deepEqual(on, { sleep: 0, steps: 1 })
  on = toggled(on, 'sleep')
  assert.deepEqual(on, { steps: 1 })
  on = toggled(on, 'runs')
  assert.deepEqual(on, { steps: 1, runs: 0 })
  for (const k of ['a', 'b', 'c', 'd']) on = toggled(on, k)
  assert.equal(Object.keys(on).length, 5)
  assert.ok(!('steps' in on))
  assert.equal(new Set(Object.values(on)).size, 5)
})

test('it opens with one from each part of life, not five of the same', () => {
  const all = ['sleep', 'activity', 'activity', 'body', 'thea'].map((area, i) =>
    series({ area, name: `m${i}` }),
  )
  assert.deepEqual(Object.keys(first(all)), ['sleep/m0', 'activity/m1', 'body/m3'])
})

test('a reading like weight, alone in a line, is zoomed to where it moves; bars always begin at zero', () => {
  const weight = series({
    how: 'latest',
    points: [70, 71, 72].map((value, i) => ({ day: `2027-01-0${i + 1}`, value })),
  })
  const line = scaleFor([weight], 'line')
  assert.ok(line.bottom > 60 && line.bottom < 70 && line.top > 72 && line.top < 80)
  assert.equal(scaleFor([weight], 'bar').bottom, 0)
  assert.equal(scaleFor([weight, series({ unit: 'h' })], 'line').bottom, 0)
})

test('a few round marks within the scale', () => {
  assert.deepEqual(ticks(0, 10.8), [0, 5, 10])
  assert.deepEqual(ticks(0, 216), [0, 100, 200])
  assert.deepEqual(ticks(69.5, 72.5), [70, 71, 72])
  assert.ok(ticks(0, 12_960).length <= 5)
})

test('bars over a long time are one for each week, what a day in it was like', () => {
  const points = Array.from({ length: 15 }, (_, i) => ({
    day: `2027-01-${String(i + 1).padStart(2, '0')}`,
    value: i === 0 ? null : i < 8 ? 2 : 4,
  }))
  const weeks = weekly(series({ points })).points
  assert.deepEqual(
    weeks.map((p) => [p.day, p.value]),
    [
      ['2027-01-01', null],
      ['2027-01-02', 2],
      ['2027-01-09', 4],
    ],
  )
})
