import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  Ease,
  Firm,
  Grip,
  Pinch,
  Snap,
  Stretch,
  Sweep,
  apart,
  closes,
  reach,
  readHand,
  sameHands,
  snapArea,
  Steady,
  type Mark,
} from './hands.ts'

/** A made-up hand: wrist below, knuckles above, thumb and forefinger this far apart. */
function hand(apart: number, x = 0.5, y = 0.5): Mark[] {
  const marks: Mark[] = Array.from({ length: 21 }, () => ({ x, y }))
  marks[0] = { x, y: y + 0.3 }
  marks[5] = marks[9] = { x, y: y + 0.1 }
  marks[4] = { x: x - apart / 2, y }
  marks[8] = { x: x + apart / 2, y }
  return marks
}

test('a hand is where its knuckles are, seen as in a mirror, so a pinch does not move it', () => {
  const open = readHand(hand(0.2, 0.2, 0.4), 4 / 3).at
  assert.ok(Math.abs(open.x - 0.8) < 1e-9)
  assert.deepEqual(readHand(hand(0.02, 0.2, 0.4), 4 / 3).at, open)
})

test('two fingers up is a sign of its own, an open hand and a fist are not', () => {
  const fingers = (up: number[]): Mark[] => {
    const marks = hand(0.3)
    for (const tip of [8, 12, 16, 20]) {
      marks[tip - 2] = { x: 0.5, y: 0.5 }
      marks[tip] = { x: 0.5, y: up.includes(tip) ? 0.3 : 0.65 }
    }
    marks[4] = { x: 0.8, y: 0.5 }
    return marks
  }
  assert.equal(readHand(fingers([8, 12]), 1).two, true)
  assert.equal(readHand(fingers([8, 12, 16, 20]), 1).two, false)
  assert.equal(readHand(fingers([8]), 1).two, false)
  assert.equal(readHand(fingers([]), 1).two, false)
})

test('how far it is open does not depend on how far away it is', () => {
  const near = readHand(hand(0.1), 1).open
  const far = readHand(
    hand(0.1).map((m) => ({ x: m.x / 2, y: m.y / 2 })),
    1,
  ).open
  assert.ok(Math.abs(near - far) < 1e-9)
})

test('fingers that tremble at the edge do not let go', () => {
  assert.equal(closes(false, 0.4), false)
  assert.equal(closes(false, 0.2), true)
  assert.equal(closes(true, 0.4), true)
  assert.equal(closes(true, 0.7), false)
})

test('the corners can be reached without leaving the picture', () => {
  const all = { left: 0, top: 0, width: 4480, height: 1440 }
  assert.deepEqual(reach({ x: 0.05, y: 0.05 }, all, 4 / 3), { x: 0, y: 0 })
  assert.deepEqual(reach({ x: 0.95, y: 0.95 }, all, 4 / 3), { x: 4480, y: 1440 })
  assert.ok(Math.abs(reach({ x: 0.5, y: 0.5 }, all, 4 / 3).x - 2240) < 1)
})

test('a still hand stands still and a fast one is followed', () => {
  const steady = new Steady()
  let last = { x: 0, y: 0 }
  for (let i = 0; i < 60; i++) last = steady.next({ x: 500 + (i % 2 ? 6 : -6), y: 300 }, i * 33)
  assert.ok(Math.abs(last.x - 500) < 2, `${last.x}`)
  for (let i = 60; i < 72; i++) last = steady.next({ x: 500 + (i - 59) * 120, y: 300 }, i * 33)
  assert.ok(1940 - last.x < 200, `${last.x}`)
})

test('two hands stay who they are, whatever order they are found in', () => {
  const [left, right] = [
    { x: 0.2, y: 0.5 },
    { x: 0.8, y: 0.5 },
  ]
  assert.deepEqual(sameHands([left, right], [right, left]), [1, 0])
  assert.deepEqual(sameHands([left, right], [{ x: 0.75, y: 0.5 }]), [1])
  assert.deepEqual(sameHands([null, right], [{ x: 0.7, y: 0.5 }, left]), [1, 0])
  assert.deepEqual(sameHands([null, null], [left]), [0])
})

test('one hand moves it, two hands pull it larger, and letting one go changes nothing', () => {
  const grip = new Grip({ left: 100, top: 100, width: 200, height: 100 }, [{ x: 150, y: 150 }])
  assert.deepEqual(grip.move([{ x: 250, y: 160 }]), {
    left: 200,
    top: 110,
    width: 200,
    height: 100,
  })
  const pair = [
    { x: 250, y: 160 },
    { x: 350, y: 160 },
  ]
  assert.deepEqual(grip.move(pair), grip.area)
  const larger = grip.move([
    { x: 200, y: 160 },
    { x: 400, y: 160 },
  ])
  assert.deepEqual(larger, { left: 100, top: 60, width: 400, height: 200 })
  assert.deepEqual(grip.move([{ x: 400, y: 160 }]), larger)
})

test('between two pictures it glides on instead of jumping', () => {
  const ease = new Ease({ x: 0, y: 0 })
  const steps = [0, 1, 2, 3].map(() => ease.next({ x: 100, y: 0 }, 16).x)
  assert.ok(steps[0] > 20 && steps[0] < 80, `${steps[0]}`)
  assert.ok(steps.every((x, i) => i === 0 || x > steps[i - 1]))
  assert.ok(steps[3] > 85 && steps[3] <= 100)
  // However often the screen is drawn, it gets as far in the same time.
  const often = new Ease({ x: 0, y: 0 })
  for (let i = 0; i < 8; i++) often.next({ x: 100, y: 0 }, 8)
  assert.ok(Math.abs(often.at.x - ease.at.x) < 0.01)
})

test('a quick pinch clicks, a long one opens the menu, a moving one drags', () => {
  const at = { x: 500, y: 300 }
  const quick = new Pinch(at, 1000)
  assert.equal(quick.move({ x: 508, y: 304 }), false)
  assert.equal(quick.end(1200), 'once')
  assert.equal(new Pinch(at, 1000).end(1900), 'right')
  const drag = new Pinch(at, 1000)
  assert.equal(drag.move({ x: 560, y: 300 }), true)
  assert.equal(drag.move(at), true, 'coming back does not make it a click again')
  assert.equal(drag.end(1100), null)
})

test('one odd picture does not change what the hand does', () => {
  const firm = new Firm(3)
  assert.deepEqual(
    [true, true, false, true].map((s) => firm.next(s)),
    [false, false, false, false],
  )
  assert.deepEqual(
    [true, true, false, false].map((s) => firm.next(s)),
    [false, true, true, true],
  )
  assert.equal(firm.next(false), false)
})

const TWO = [
  { left: 0, top: 0, width: 2560, height: 1440, main: true },
  { left: 2560, top: 174, width: 1920, height: 1080, main: false },
]

test('at the edge of a screen a window snaps: the top fills it, the sides take half, the corners a quarter', () => {
  const to = (x: number, y: number) => {
    const snap = new Snap()
    snap.next({ x, y }, TWO, 0)
    return snap.next({ x, y }, TWO, 400)?.to ?? null
  }
  assert.equal(to(1200, 4), 'full')
  assert.equal(to(4, 700), 'left')
  assert.equal(to(4, 20), 'top-left')
  assert.equal(to(4, 1430), 'bottom-left')
  assert.equal(to(1200, 700), null)
  assert.equal(to(1200, 1438), null)
  assert.equal(to(3500, 60), 'full', 'above the lower screen counts as its top')
  assert.equal(to(4478, 700), 'right')
})

test('passing over the edge between two screens snaps nothing', () => {
  const snap = new Snap()
  assert.equal(snap.next({ x: 2540, y: 700 }, TWO, 0), null)
  assert.equal(snap.next({ x: 2580, y: 700 }, TWO, 60), null)
  assert.equal(snap.next({ x: 2700, y: 700 }, TWO, 120), null)
  assert.equal(snap.next({ x: 2550, y: 700 }, TWO, 200), null)
  assert.equal(snap.next({ x: 2552, y: 700 }, TWO, 600)?.to, 'right', 'staying there does')
})

test('where a snapped window goes', () => {
  assert.deepEqual(snapArea('full', TWO[1]), { left: 2560, top: 174, width: 1920, height: 1080 })
  assert.deepEqual(snapArea('right', TWO[0]), { left: 1280, top: 0, width: 1280, height: 1440 })
  assert.deepEqual(snapArea('bottom-left', TWO[0]), { left: 0, top: 720, width: 1280, height: 720 })
})

test('how far two pinches are apart is measured in hands, wherever the hands are', () => {
  const near = (size: number) => {
    const one = (x: number) =>
      readHand(
        hand(0.02, 0, 0).map((m) => ({ x: x + m.x * size, y: 0.5 + m.y * size })),
        4 / 3,
      )
    // The same two hands, this many palms apart, near the camera and far from it.
    return apart(one(0.5), one(0.5 + (1.5 * 0.2 * size) / (4 / 3)), 4 / 3)
  }
  assert.ok(Math.abs(near(1) - 1.5) < 0.01)
  assert.ok(Math.abs(near(0.4) - 1.5) < 0.01)
})

test('two pinches pulled apart open the workshop, and pushed together they close it', () => {
  // Pinches that nearly touch are a palm or so apart for the camera.
  const pull = Stretch.from(1.4, false)!
  assert.equal(pull.next(2.5), null)
  assert.equal(pull.next(4), 'open')
  assert.equal(pull.next(5), null) // once
  // Far apart is a window being resized, unless there's a workshop to put away.
  assert.equal(Stretch.from(3, false), null)
  const push = Stretch.from(4, true)!
  assert.equal(push.next(3), null)
  assert.equal(push.next(1.5), 'close')
  assert.equal(Stretch.from(1.2, true), null) // already together: nothing to push
})

/** The same with every finger's joint and tip: up, or curled into the palm. */
function fingers(up: boolean[], thumb = 0.2): Mark[] {
  const marks = hand(thumb)
  ;[6, 10, 14, 18].forEach((joint, i) => {
    marks[joint] = { x: 0.5, y: 0.52 }
    marks[joint + 2] = { x: 0.5, y: up[i] ? 0.35 : 0.68 }
  })
  marks[4] = { x: marks[8].x - thumb, y: marks[8].y }
  return marks
}

test('a fist and a flat hand are told from a pinch', () => {
  const fist = readHand(fingers([false, false, false, false], 0.1), 1)
  assert.ok(fist.fist && !fist.flat)
  const flat = readHand(fingers([true, true, true, true]), 1)
  assert.ok(flat.flat && !flat.fist)
  // Thumb and forefinger together, the others curled: many people pinch like that.
  assert.ok(!readHand(fingers([false, false, false, false], 0.02), 1).fist)
})

test('the same movement of the hand covers the screens, whatever the shape of the picture', () => {
  const all = { left: 0, top: 0, width: 1000, height: 1000 }
  const narrow = reach({ x: 0.6, y: 0.5 }, all, 4 / 3).x - reach({ x: 0.5, y: 0.5 }, all, 4 / 3).x
  const wide = reach({ x: 0.575, y: 0.5 }, all, 16 / 9).x - reach({ x: 0.5, y: 0.5 }, all, 16 / 9).x
  assert.ok(Math.abs(narrow - wide) < 1)
})

test('only a quick, long movement of a flat hand sweeps', () => {
  // In heights of the picture: on two monitors the same movement is far more pixels than on one.
  const run = (perSecond: number, flat = true) => {
    const sweep = new Sweep()
    let found = false
    for (let i = 0; i < 20; i++)
      found = sweep.next(flat, { x: i * 0.016 * perSecond, y: 0 }, i * 16) || found
    return found
  }
  assert.ok(run(3.5))
  assert.equal(run(1.2), false)
  assert.equal(run(3.5, false), false)
  // A tracker that jumps once isn't a sweep.
  const jump = new Sweep()
  assert.equal(jump.next(true, { x: 0, y: 0 }, 0), false)
  assert.equal(jump.next(true, { x: 0.9, y: 0 }, 16), false)
  assert.equal(jump.next(true, { x: 0.9, y: 0 }, 32), false)
})
