import assert from 'node:assert/strict'
import { test } from 'node:test'

import type { FocusSession, ProjectTile, Task } from './api-client.ts'
import type { Job } from './jobs.ts'
import { matters } from './matters.ts'

const NOW = new Date('2027-01-01T10:00:00Z')
const task = { id: 1, title: 'Write the intro' } as Task
const session = {
  tasks: [task],
  startedAt: '2027-01-01T09:45:00Z',
  until: '2027-01-01T10:30:00Z',
  hardcore: false,
} as FocusSession
const job = { id: 'a', title: 'Compare laptops', state: 'running' } as Job
const broken = { name: 'Kite', health: 'problem', state: 'Failed' } as ProjectTile
const fine = { name: 'Kite', health: 'ok', state: 'Ready' } as ProjectTile
const none = { session: null, jobs: [], projects: [], tasks: [], now: NOW }

test('a focus session comes before everything, then her work, then what broke', () => {
  const all = { ...none, session, jobs: [job], projects: [broken], tasks: [task] }
  assert.equal(matters(all)?.value, 'Write the intro')
  assert.match(matters(all)?.label ?? '', /In focus, 30 min left/)
  assert.equal(matters({ ...all, session: null })?.value, 'Compare laptops')
  const third = matters({ ...all, session: null, jobs: [] })
  assert.match(third?.value ?? '', /Kite/)
  assert.equal(third?.alert, true)
})

test('says when it cannot be ended', () => {
  assert.match(
    matters({ ...none, session: { ...session, hardcore: true } })?.label ?? '',
    /^Locked in/,
  )
})

test('otherwise it offers to start on the first task, and projects that are fine stay quiet', () => {
  const offered = matters({ ...none, projects: [fine], tasks: [task] })
  assert.equal(offered?.label, 'Start a focus session')
  assert.equal(offered?.value, 'Write the intro')
  assert.equal(matters({ ...none, projects: [fine] }), null)
})
