import assert from 'node:assert/strict'
import { test } from 'node:test'

import { ELSEWHERE, watch, type Elsewhere, type LiveEvent } from './live.ts'

const play = (events: LiveEvent[], from: Elsewhere = ELSEWHERE) => events.reduce(watch, from)
const room = (state: 'idle' | 'listening' | 'hearing' | 'speaking'): LiveEvent => ({
  type: 'room',
  room: 'office',
  state,
})
const heard = (text: string): LiveEvent => ({ type: 'heard', room: 'office', text })
const done = (reply: string): LiveEvent => ({ type: 'done', sessionId: 4, reply, createdAt: '' })

test('the orb follows a conversation in the room', () => {
  let now = play([room('listening')])
  assert.equal(now.orb, 'listening')
  now = play([room('hearing')], now)
  assert.deepEqual([now.orb, now.hearing], ['listening', true])
  now = play([heard("What's on today?"), room('idle')], now)
  assert.equal(now.orb, 'thinking')
  now = play([{ type: 'delta', text: 'You are ' }, room('speaking')], now)
  assert.equal(now.orb, 'speaking')
  now = play([{ type: 'delta', text: 'clear.' }, done('You are clear.'), room('listening')], now)
  assert.equal(now.orb, 'listening')
  assert.equal(play([room('idle')], now).orb, 'idle')
})

test('question and answer appear as they happen', () => {
  const now = play([
    heard('Hi'),
    { type: 'session', sessionId: 4 },
    { type: 'delta', text: 'Hey ' },
    { type: 'delta', text: 'you.' },
  ])
  assert.deepEqual(now.turn, { question: 'Hi', reply: 'Hey you.', sessionId: 4, over: false })
  assert.equal(play([done('Hey you.')], now).turn?.over, true)
})

test('adding to a request drops the answer that was being written', () => {
  const now = play([
    heard('Open Spotify'),
    { type: 'delta', text: 'Opening' },
    heard('and play it'),
  ])
  assert.deepEqual([now.turn?.question, now.turn?.reply], ['and play it', null])
})

test('a finished reply that is never spoken leaves nobody thinking', () => {
  assert.equal(play([heard('Hi'), done('Hey.'), room('idle')]).orb, 'idle')
  assert.equal(play([heard('Hi'), { type: 'error', detail: 'x', reply: 'Hm.' }]).orb, 'idle')
})

test('a question goes away once it is answered somewhere else', () => {
  const tool = { type: 'tool', sessionId: 4, callId: 'a', name: 'x', label: null } as const
  const approval = {
    type: 'approval',
    sessionId: 4,
    approvalId: 'a',
    tool: 'x',
    summary: 'Send it',
    arguments: {},
    expiresAt: '',
  } as const
  const now = play([heard('Hi'), { ...tool, status: 'running' }, approval])
  assert.equal(now.approvals.length, 1)
  assert.equal(play([{ ...tool, status: 'done' }], now).approvals.length, 0)
})

test('what she is doing shows while a tool runs', () => {
  const tool = { type: 'tool', sessionId: 4, callId: 'a', name: 'x', label: 'Checking' } as const
  const now = play([heard('Hi'), { ...tool, status: 'running' }])
  assert.equal(now.activity, 'Checking')
  assert.equal(play([{ ...tool, status: 'done' }], now).activity, null)
})
