import assert from 'node:assert/strict'
import { test } from 'node:test'

import { faces, layoutFrom, LAYOUTS } from './projection.ts'

test('one face for a screen, a flipped one for one sheet of glass, four for a pyramid', () => {
  assert.equal(faces('plain').length, 1)
  assert.match(faces('glass')[0].transform, /scaleY\(-1\)/)
  const four = faces('pyramid')
  assert.equal(four.length, 4)
  assert.equal(new Set(four.map((f) => f.transform)).size, 4)
})

test('every face of the pyramid stays on its own side of the middle', () => {
  const [size] = faces('pyramid').map((f) => f.size)
  for (const { left, top } of faces('pyramid')) {
    assert.ok(left - size / 2 >= 0 && left + size / 2 <= 100)
    assert.ok(top - size / 2 >= 0 && top + size / 2 <= 100)
  }
  const centres = faces('pyramid').map((f) => Math.hypot(f.left - 50, f.top - 50))
  assert.ok(centres.every((d) => Math.abs(d - centres[0]) < 1e-9))
})

test('what the address asks for, or else a plain screen', () => {
  for (const { name } of LAYOUTS) assert.equal(layoutFrom(`#${name}`), name)
  assert.equal(layoutFrom(''), 'plain')
  assert.equal(layoutFrom('#sideways'), 'plain')
})
