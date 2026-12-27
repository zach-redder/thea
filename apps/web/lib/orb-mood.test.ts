import assert from 'node:assert/strict'
import { test } from 'node:test'

import { moodOf, sendsWave } from './orb-mood.ts'

const still = {
  state: 'idle',
  level: 0,
  thinkingFor: 0,
  helpers: 0,
  asking: false,
  hour: 14,
} as const

test('calm by day', () => {
  assert.deepEqual(moodOf(still), { voice: 0, think: 0, listen: 0, alert: 0, tired: 0 })
})

test('she thinks harder the longer it takes', () => {
  const soon = moodOf({ ...still, state: 'thinking', thinkingFor: 500 })
  const later = moodOf({ ...still, state: 'thinking', thinkingFor: 9000 })
  assert.equal(soon.think, 1)
  assert.ok(later.think > 1.5)
})

test('work in the background shows a little', () => {
  const mood = moodOf({ ...still, helpers: 2 })
  assert.ok(mood.think > 0 && mood.think < 1)
})

test('waiting for an answer, she is alert, even at night', () => {
  const mood = moodOf({ ...still, asking: true, hour: 2 })
  assert.deepEqual([mood.alert, mood.tired], [1, 0])
})

test('at night she is tired, less so while she talks', () => {
  assert.equal(moodOf({ ...still, hour: 23 }).tired, 1)
  assert.equal(moodOf({ ...still, hour: 4 }).tired, 1)
  assert.equal(moodOf({ ...still, hour: 7 }).tired, 0)
  const talking = moodOf({ ...still, state: 'speaking', level: 0.5, hour: 23 }).tired
  assert.ok(talking > 0 && talking < 1)
})

test('a wave of light runs over her when she starts to listen, to speak or to ask', () => {
  const calm = { state: 'idle', asking: false } as const
  assert.ok(sendsWave(calm, { state: 'listening', asking: false }))
  assert.ok(sendsWave({ state: 'thinking', asking: false }, { state: 'speaking', asking: false }))
  assert.ok(sendsWave(calm, { state: 'idle', asking: true }))
  assert.ok(!sendsWave(calm, { state: 'thinking', asking: false }))
  assert.ok(!sendsWave({ state: 'speaking', asking: false }, calm))
  assert.ok(!sendsWave({ state: 'listening', asking: true }, { state: 'listening', asking: true }))
})
