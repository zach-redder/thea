import assert from 'node:assert/strict'
import { test } from 'node:test'

import { changes, shown, summary } from './about.ts'

const fields = [
  { name: 'name', type: 'text' },
  { name: 'closeness', type: 'number' },
  { name: 'shared_interests', type: 'words' },
  { name: 'favorite', type: 'yes_no' },
  { name: 'steps', type: 'other' },
] as const

test('only what was changed is saved, each as its own kind of value', () => {
  const before = { name: 'Ann', closeness: '3', shared_interests: '', favorite: '' }
  const now = { name: 'Ann ', closeness: '5', shared_interests: 'chess, , tea', favorite: 'yes' }
  assert.deepEqual(changes([...fields], before, now), {
    closeness: 5,
    shared_interests: ['chess', 'tea'],
    favorite: true,
  })
  assert.deepEqual(changes([...fields], before, { ...before, closeness: '' }), { closeness: null })
})

test('values are shown the way they are typed', () => {
  assert.equal(shown(['a', 'b']), 'a, b')
  assert.equal(shown(false), 'no')
  assert.equal(shown(null), '')
})

test('a record is summed up in a line, without its name', () => {
  const values = [
    { name: 'name', value: 'Ann' },
    { name: 'closeness', value: 5 },
    { name: 'favorite', value: true },
    { name: 'steps', value: [{ do: 'x' }] },
  ]
  assert.equal(summary(values, 'name'), 'Closeness: 5. Favorite: yes')
})
