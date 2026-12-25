import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  add,
  arrange,
  expire,
  fromLive,
  fromNote,
  glide,
  home,
  screenAt,
  speedOf,
  staysFor,
  type Item,
  type Screen,
} from './hologram.ts'

const MAIN: Screen = { left: 0, top: 0, width: 2560, height: 1400, main: true }
const SIDE: Screen = { left: 2560, top: 174, width: 1920, height: 1040, main: false }
const words = (text: string, now = 0) => fromNote({ title: 'THEA', body: text, tag: 'thea' }, now)!

test('a note becomes what it is about', () => {
  const reminder = fromNote({ title: 'Reminder', body: 'Call the bank', tag: 'reminder-7' }, 0)
  assert.deepEqual(reminder?.shape, { kind: 'reminder', id: 7, text: 'Call the bank' })
  assert.equal(reminder?.until, null) // it waits for him
  const leave = fromNote({ title: 'Leave now', body: 'Dentist at 3', tag: 'go-3' }, 0)
  assert.deepEqual(leave?.shape, {
    kind: 'alert',
    title: 'Leave now',
    text: 'Dentist at 3',
    urgent: true,
  })
  const soon = fromNote({ title: 'Dentist in 10 min', body: 'Starts at 3.', tag: 'soon-3' }, 0)
  assert.equal(soon?.shape.kind === 'alert' && soon.shape.urgent, false)
  assert.deepEqual(words('Hello').shape, { kind: 'words', title: null, text: 'Hello' })
  // Approvals have an instrument of their own, with buttons.
  assert.equal(
    fromNote({ title: 'THEA needs your OK', body: 'Send it', tag: 'approval-1' }, 0),
    null,
  )
})

test('live events that have something to show', () => {
  const weather = { kind: 'music', title: 'Song', by: 'Band' } as const
  assert.equal(fromLive({ type: 'show', view: weather }, 0)?.shape, weather)
  const saved = fromLive({ type: 'changed', area: 'x', title: 'Reminder set', detail: 'Tea' }, 0)
  assert.deepEqual(saved?.shape, { kind: 'saved', title: 'Reminder set', text: 'Tea' })
  assert.equal(fromLive({ type: 'changed', area: 'x', title: null, detail: null }, 0), null)
  assert.equal(fromLive({ type: 'stop' }, 0), null)
})

test('the same words said twice show once', () => {
  let items = add([], words('Welcome back', 0), 0)
  items = add(items, words('Welcome  back ', 5_000), 5_000)
  assert.equal(items.length, 1)
  items = add(items, words('Welcome back', 60_000), 60_000)
  assert.equal(items.length, 2)
})

test('a new instrument of the same kind takes the place of the old one', () => {
  const pc = () => fromLive({ type: 'show', view: { kind: 'instrument', name: 'pc' } }, 0)!
  const day = fromLive({ type: 'show', view: { kind: 'instrument', name: 'day' } }, 0)!
  const items = add(add(add([], pc(), 0), day, 0), pc(), 0)
  assert.deepEqual(
    items.map((i) => i.key),
    ['day', 'pc'],
  )
})

test('too many at once: the oldest goes, but never one he holds or has to answer', () => {
  let items: Item[] = [{ ...words('kept'), at: { x: 5, y: 5 } }]
  items = add(items, fromNote({ title: 'Reminder', body: 'r', tag: 'reminder-1' }, 0)!, 0)
  for (let i = 0; i < 6; i++) items = add(items, words(`number ${i}`), 0)
  const texts = items.map((i) => ('text' in i.shape ? i.shape.text : ''))
  assert.ok(texts.includes('kept') && texts.includes('r'))
  assert.ok(!texts.includes('number 0') && texts.includes('number 5'))
})

test('things leave by themselves, later when there is more to read', () => {
  assert.ok(staysFor('Hi') < staysFor('word '.repeat(40)))
  assert.ok(staysFor('word '.repeat(4000)) <= 30_000)
  const item = words('Hi', 0)
  assert.equal(expire([item], item.until! - 1, null).length, 1)
  assert.equal(expire([item], item.until!, null).length, 0)
  assert.equal(expire([item], item.until!, item.id).length, 1) // he's looking at it
  assert.equal(expire([{ ...item, at: { x: 1, y: 1 } }], item.until!, null).length, 1) // he put it there
})

test('instruments stack on the side of the orb with room, and stay on its screen', () => {
  const sizes = [
    { width: 360, height: 300 },
    { width: 360, height: 200 },
  ]
  const right = arrange(sizes, { x: 2400, y: 1200 }, MAIN)
  assert.ok(right.every((p) => p.x + 360 < 2400)) // the orb is at the right edge: to its left
  assert.ok(right.every((p, i) => p.y >= 0 && p.y + sizes[i].height <= 1400))
  assert.ok(right[1].y >= right[0].y + 300 || right[0].y >= right[1].y + 200) // no overlap
  const left = arrange(sizes, { x: 2700, y: 600 }, SIDE)
  assert.ok(left.every((p) => p.x > 2700))
})

test('a full column goes on beside it', () => {
  const sizes = Array.from({ length: 4 }, () => ({ width: 360, height: 500 }))
  const places = arrange(sizes, { x: 2400, y: 700 }, MAIN)
  assert.ok(new Set(places.map((p) => p.x)).size > 1)
  assert.ok(places.every((p) => p.y >= 0 && p.y + 500 <= 1400))
})

test('the orb lives on a screen, also after one is unplugged', () => {
  assert.equal(screenAt({ x: 3000, y: 500 }, [MAIN, SIDE]), SIDE)
  assert.equal(screenAt({ x: 9000, y: 500 }, [MAIN, SIDE]), SIDE)
  assert.deepEqual(home(null, [MAIN, SIDE]), { x: 2560 - 156, y: 1400 - 156 })
  const back = home({ x: 4000, y: 600 }, [MAIN])
  assert.ok(back.x <= 2560 && back.y <= 1400)
})

test('something thrown glides on and stops, or leaves the screen', () => {
  const soft = glide({ x: 1000, y: 700 }, { x: 0.2, y: 0 }, [MAIN])
  assert.ok(soft.to.x > 1000 && !soft.gone)
  const hard = glide({ x: 2300, y: 700 }, { x: 4, y: 0 }, [MAIN])
  assert.ok(hard.gone)
  // From one screen to the next is not away.
  assert.ok(!glide({ x: 2400, y: 700 }, { x: 1.5, y: 0 }, [MAIN, SIDE]).gone)
})

test('the speed of a throw is that of its last moments, also when the browser reports few of them', () => {
  const slowThenFast = speedOf(
    [
      [0, { x: 0, y: 0 }],
      [500, { x: 50, y: 0 }],
      [540, { x: 250, y: 0 }],
    ],
    [550, { x: 300, y: 0 }],
  )
  assert.equal(slowThenFast.x, 5)
  const onlyOne = speedOf(
    [
      [0, { x: 0, y: 0 }],
      [100, { x: 500, y: 0 }],
    ],
    [101, { x: 500, y: 0 }],
  )
  assert.ok(onlyOne.x > 4)
  // Held still before letting go: put down, not thrown.
  assert.equal(
    speedOf(
      [
        [0, { x: 0, y: 0 }],
        [100, { x: 500, y: 0 }],
      ],
      [400, { x: 500, y: 0 }],
    ).x,
    0,
  )
})
