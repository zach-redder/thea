import assert from 'node:assert/strict'
import { test } from 'node:test'

import type { Task } from './api-client.ts'
import { grouped, whenText } from './tasks.ts'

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

test('what is for today, what is coming, and what can wait', () => {
  const today = task({ id: 1, pressing: true, dueOn: TODAY })
  const coming = task({ id: 2, dueOn: '2027-01-02' })
  const some = task({ id: 3 })
  const groups = grouped([today, some, coming])
  assert.deepEqual(
    groups.map((g) => [g.title, g.tasks.map((t) => t.id)]),
    [
      ['For today', [1]],
      ['Coming up', [2]],
      ['Whenever', [3]],
    ],
  )
  assert.deepEqual(
    grouped([some]).map((g) => g.title),
    ['Whenever'],
  )
})
