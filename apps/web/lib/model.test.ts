import assert from 'node:assert/strict'
import { test } from 'node:test'

import { build, opening, pick, project, Turntable, type Part } from './model.ts'

const part = (name: string, over: Partial<Part> = {}): Part => ({
  name,
  shape: 'box',
  size: [1, 1, 1],
  at: [0, 0, 0],
  tilt: [0, 0, 0],
  repeat: 1,
  note: '',
  ...over,
})
const VIEW = { yaw: 0, pitch: 0, open: 0, size: 400 }

test('whatever its size, a model fills the same space, with its middle in the middle', () => {
  const small = build([part('a', { size: [2, 4, 2], at: [10, 10, 10] })])
  const large = build([part('a', { size: [200, 400, 200] })])
  const far = (m: typeof small) =>
    Math.max(...m.flatMap((p) => p.lines.flat().map((v) => Math.hypot(...v))))
  assert.ok(Math.abs(far(small) - 1) < 1e-6 && Math.abs(far(large) - 1) < 1e-6)
})

test('a repeated part stands around the upright axis', () => {
  const blades = build([part('blade', { at: [3, 0, 0], size: [1, 0.2, 0.4], repeat: 4 })])
  assert.equal(blades.length, 4)
  const [a, , c] = blades.map((b) => b.middle)
  assert.ok(Math.abs(a[0] + c[0]) < 1e-9 && Math.abs(a[2] + c[2]) < 1e-9)
  assert.ok(blades.every((b) => b.part === 0))
})

test('taken apart, no two parts sit in the same place, not even ones inside each other', () => {
  const model = build([
    part('shell', { shape: 'cylinder', size: [4, 6, 4] }),
    part('core', { shape: 'ball', size: [2, 2, 2] }),
    part('rod', { shape: 'cylinder', size: [0.5, 8, 0.5] }),
    part('arm', { at: [3, 0, 0] }),
  ])
  const places = model.map((p) => p.middle.map((v, i) => v + p.away[i]))
  places.forEach((a, i) =>
    places.slice(i + 1).forEach((b) => {
      assert.ok(Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) > 0.3)
    }),
  )
})

test('it opens as it grows', () => {
  assert.equal(opening(1), 0)
  assert.equal(opening(0.6), 0)
  assert.ok(opening(1.5) > 0.2 && opening(1.5) < 1)
  assert.equal(opening(2), 1)
})

test('what is nearer looks bigger, and up is up', () => {
  const near = project([0.5, 0, 0.8], VIEW)
  const far = project([0.5, 0, -0.8], VIEW)
  assert.ok(near.x > far.x && far.x > 200)
  assert.ok(project([0, 0.5, 0], VIEW).y < 200)
})

test('pointing at a part finds it, and the small one in front of the big one', () => {
  const model = build([part('case', { size: [4, 4, 4] }), part('chip', { size: [0.8, 0.8, 0.8] })])
  assert.equal(pick(model, { x: 200, y: 200 }, VIEW), 1)
  assert.equal(pick(model, { x: 110, y: 110 }, VIEW), 0)
  assert.equal(pick(model, { x: 2, y: 2 }, VIEW), null)
})

test('it turns with the hand, spins on when let go, and settles', () => {
  const table = new Turntable()
  table.hold()
  for (let i = 0; i < 10; i++) table.turn(20, 0, 16)
  const held = table.yaw
  assert.ok(held > 0.5)
  table.release()
  table.step(16)
  const first = table.yaw - held
  assert.ok(first > 0.02)
  for (let i = 0; i < 400; i++) table.step(16)
  const before = table.yaw
  table.step(16)
  assert.ok(table.yaw - before < first / 5)
  table.hold()
  table.turn(0, 5000, 16)
  assert.ok(Math.abs(table.pitch) <= Math.PI / 2)
})

test('taken apart, even a long row of parts stays inside its frame', () => {
  const stages = Array.from({ length: 12 }, (_, i) => part(`stage ${i}`, { at: [0, i * 2, 0] }))
  const look = { ...VIEW, open: 1 }
  for (const p of build(stages)) {
    const { y } = project(p.middle.map((v, i) => v + p.away[i]) as [number, number, number], look)
    assert.ok(y > 0 && y < 400, `${y}`)
  }
})
