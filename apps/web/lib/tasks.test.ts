import assert from 'node:assert/strict'
import { test } from 'node:test'

import type { Task } from './api-client.ts'
import { focusWith, kindOf, sessionTime, split, whenFor, whenText } from './tasks.ts'

const TODAY = '2026-12-28'
const task = (over: Partial<Task>): Task => ({
  id: 1,
  title: 'x',
  notes: null,
  project: null,
  dueOn: null,
  repeats: null,
  important: false,
  minutes: null,
  state: 'open',
  pressing: false,
  late: false,
  source: 'zach',
  sourceUrl: null,
  ...over,
})

test('says when a task is for, in words', () => {
  assert.equal(whenText(task({}), TODAY), '')
  assert.equal(whenText(task({ dueOn: TODAY }), TODAY), 'Today')
  assert.equal(whenText(task({ dueOn: '2026-12-29' }), TODAY), 'Tomorrow')
  assert.equal(whenText(task({ dueOn: '2026-12-27' }), TODAY), '1 day late')
  assert.equal(whenText(task({ dueOn: '2026-12-18' }), TODAY), '10 days late')
  assert.match(whenText(task({ dueOn: '2027-01-09' }), TODAY), /9/)
  assert.equal(whenText(task({ repeats: 'daily' }), TODAY), 'Every day')
  assert.equal(whenText(task({ repeats: 'mon, wed' }), TODAY), 'Every mon, wed')
})

test('the day by itself, and everything saved for later in its own groups', () => {
  const now = task({ id: 1, pressing: true, dueOn: TODAY })
  const coming = task({ id: 2, dueOn: '2027-01-02' })
  const some = task({ id: 3 })
  const resting = task({ id: 4, repeats: 'sat, sun' })
  const found = split({ today: TODAY, items: [now, some, coming], resting: [resting], done: [] })
  assert.deepEqual(
    found.today.map((t) => t.id),
    [1],
  )
  assert.deepEqual(
    found.later.map((g) => [g.title, g.tasks.map((t) => t.id)]),
    [
      ['On a day', [2]],
      ['No day yet', [3]],
      ['Comes back by itself', [4]],
    ],
  )
})

test('no empty groups', () => {
  const found = split({ today: TODAY, items: [], resting: [], done: [] })
  assert.deepEqual(found, { today: [], later: [] })
})

test('a new task is for today unless something else is picked', () => {
  assert.deepEqual(whenFor('today', TODAY), { dueOn: TODAY, repeats: null })
  assert.deepEqual(whenFor('tomorrow', TODAY), { dueOn: '2026-12-29', repeats: null })
  assert.deepEqual(whenFor('daily', TODAY), { dueOn: null, repeats: 'daily' })
  assert.deepEqual(whenFor('none', TODAY), { dueOn: null, repeats: null })
  assert.equal(kindOf({ dueOn: TODAY, repeats: null }, TODAY), 'today')
  assert.equal(kindOf({ dueOn: '2026-12-29', repeats: null }, TODAY), 'tomorrow')
  assert.equal(kindOf({ dueOn: '2027-02-01', repeats: null }, TODAY), 'day')
  assert.equal(kindOf({ dueOn: null, repeats: 'mon, wed' }, TODAY), 'days')
  assert.equal(kindOf({ dueOn: null, repeats: null }, TODAY), 'none')
})

test('one more task joins the session and keeps its end', () => {
  const now = new Date('2026-12-28T10:00:00Z')
  const session = {
    tasks: [task({ id: 1 })],
    startedAt: '2026-12-28T09:48:00Z',
    until: '2026-12-28T10:18:00Z',
    hardcore: false,
    locked: false,
    freeFor: null,
    keptOut: [],
  }
  assert.deepEqual(focusWith(null, 2, 25, now), { taskIds: [2], minutes: 25 })
  assert.deepEqual(focusWith(session, 2, 90, now), { taskIds: [1, 2], minutes: 18 })
  assert.deepEqual(focusWith({ ...session, until: null }, 2, 90, now), {
    taskIds: [1, 2],
    minutes: null,
  })
  assert.equal(sessionTime(session, now), '18 min left')
  assert.equal(sessionTime({ ...session, until: null }, now), '12 min in')
})
