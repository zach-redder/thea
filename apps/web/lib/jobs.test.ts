import assert from 'node:assert/strict'
import { test } from 'node:test'

import { far, news, took, type Job } from './jobs.ts'

const job = (more: Partial<Job> = {}): Job => ({
  id: 'a',
  title: 'Compare tents',
  state: 'running',
  steps: ['Search', 'Compare', 'Write', 'Check'],
  done: 1,
  now: '',
  notes: [],
  report: '',
  told: false,
  tellAt: null,
  startedAt: '2026-12-25T18:00:00Z',
  endedAt: null,
  ...more,
})

test('how far a job is, also within the step it is on', () => {
  assert.equal(far(job({ state: 'paused' })), 0.25)
  assert.ok(far(job())! > 0.25 && far(job())! < 0.5)
  assert.equal(far(job({ steps: [], done: 0 })), null) // no plan yet
  assert.equal(far(job({ state: 'done', steps: [], done: 0 })), 1)
})

test('a job shows itself when it starts and when it is over, not at every step', () => {
  assert.deepEqual(news([], [job()]), ['a'])
  assert.deepEqual(news([job()], [job({ done: 2 })]), [])
  assert.deepEqual(news([job()], [job({ state: 'done' })]), ['a'])
  assert.deepEqual(news([job()], [job({ state: 'paused' })]), ['a'])
  assert.deepEqual(news([job({ state: 'paused' })], [job()]), ['a'])
})

test('how long it took, or has been at it', () => {
  const at = (iso: string) => Date.parse(iso)
  assert.equal(took(job(), at('2026-12-25T18:00:40Z')), 'under a minute')
  assert.equal(took(job(), at('2026-12-25T18:12:10Z')), '12 min')
  assert.equal(took(job({ endedAt: '2026-12-25T19:05:00Z' }), 0), '1 h 5 min')
})
