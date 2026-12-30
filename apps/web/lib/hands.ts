/**
 * His hands in front of the camera, as something to hold things with. Only numbers: finding the hands in the picture is
 * MediaPipe's job (components/hologram/hands.tsx), and the picture never leaves that component.
 */

import { screenAt, type Point, type Screen } from './hologram.ts'

export type Mark = { x: number; y: number }
export type Area = { left: number; top: number; width: number; height: number }

// MediaPipe's numbers for the points of a hand.
const [WRIST, THUMB, FOREFINGER, FIRST_KNUCKLE, MIDDLE_KNUCKLE, LAST_KNUCKLE] = [0, 4, 8, 5, 9, 17]
const CLOSED = 0.3
const OPEN = 0.45
// Joint and tip of the other fingers; the forefinger is first.
const FINGERS = [
  [6, 8],
  [10, 12],
  [14, 16],
  [18, 20],
]
// The part of the picture that covers all the screens: a hand at the very edge is only half seen.
const EDGE = { wide: 0.93, top: 0.2, bottom: 0.78 } // in heights of the picture

const between = (a: Mark, b: Mark, aspect: number) => Math.hypot((a.x - b.x) * aspect, a.y - b.y)

export type Hand = {
  /** Where it is (0..1, as in a mirror): its knuckles, which stay put while the fingers pinch. */
  at: Point
  /** How far thumb and forefinger are apart, in palms. */
  open: number
  /** Two fingers up and the others down: the sign for scrolling. */
  two: boolean
  /** All fingers curled in, without being a pinch. */
  fist: boolean
  /** All fingers up. */
  flat: boolean
  /** Where thumb and forefinger meet, and how big the hand is, both as the camera sees them. */
  pinch: Point
  palm: number
}

/** Whether each finger's tip is farther from the wrist than its joint, by this much. */
const stretched = (marks: Mark[], aspect: number, by: number) =>
  FINGERS.map(
    ([joint, tip]) =>
      between(marks[tip], marks[WRIST], aspect) > between(marks[joint], marks[WRIST], aspect) * by,
  )

export function readHand(marks: Mark[], aspect: number): Hand {
  const [first, middle, wrist] = [marks[FIRST_KNUCKLE], marks[MIDDLE_KNUCKLE], marks[WRIST]]
  // A hand that points at the camera looks short, one on its side looks narrow: the longer one is right.
  const palm = Math.max(
    between(wrist, middle, aspect),
    between(first, marks[LAST_KNUCKLE], aspect) * 1.3,
    1e-6,
  )
  const up = stretched(marks, aspect, 1.12)
  const open = between(marks[THUMB], marks[FOREFINGER], aspect) / palm
  return {
    at: { x: 1 - (first.x + middle.x) / 2, y: (first.y + middle.y) / 2 },
    open,
    two: up[0] && up[1] && !up[2] && !up[3],
    fist: open > CLOSED && !stretched(marks, aspect, 1).some(Boolean),
    flat: up.every(Boolean),
    pinch: {
      x: (marks[THUMB].x + marks[FOREFINGER].x) / 2,
      y: (marks[THUMB].y + marks[FOREFINGER].y) / 2,
    },
    palm,
  }
}

/** How far two pinches are apart, in palms: the same near the camera and far from it. */
export const apart = (a: Hand, b: Hand, aspect: number): number =>
  between(a.pinch, b.pinch, aspect) / ((a.palm + b.palm) / 2)

/** Whether it holds something now. Letting go takes more than it took to take hold. */
export const closes = (holding: boolean, open: number): boolean => open < (holding ? OPEN : CLOSED)

/** From a place in the picture to one on the screens. A wide picture doesn't ask for longer arms. */
export function reach(at: Point, all: Area, aspect: number): Point {
  const half = EDGE.wide / aspect / 2
  const part = (value: number, low: number, high: number) =>
    Math.max(0, Math.min(1, (value - low) / (high - low)))
  return {
    x: all.left + part(at.x, 0.5 - half, 0.5 + half) * all.width,
    y: all.top + part(at.y, EDGE.top, EDGE.bottom) * all.height,
  }
}

const REST_HZ = 1
const PER_SPEED = 0.006 // Hz for every pixel a second

/** Takes the tremble out of a hand that's still without lagging behind one that moves (a One Euro filter). */
export class Steady {
  private last: { at: Point; speed: Point; ms: number } | null = null

  /** Pixels a second. */
  get speed(): Point {
    return this.last?.speed ?? { x: 0, y: 0 }
  }

  next(to: Point, ms: number): Point {
    const { last } = this
    if (!last || ms - last.ms > 500) {
      this.last = { at: to, speed: { x: 0, y: 0 }, ms }
      return to
    }
    const seconds = Math.max(0.001, (ms - last.ms) / 1000)
    const share = (hz: number) => 1 / (1 + 1 / (2 * Math.PI * hz * seconds))
    const one = (now: number, before: number, was: number) => {
      const speed = was + share(1) * ((now - before) / seconds - was)
      return { at: before + share(REST_HZ + PER_SPEED * Math.abs(speed)) * (now - before), speed }
    }
    const [x, y] = [one(to.x, last.at.x, last.speed.x), one(to.y, last.at.y, last.speed.y)]
    this.last = { at: { x: x.at, y: y.at }, speed: { x: x.speed, y: y.speed }, ms }
    return this.last.at
  }
}

const CATCH_UP_MS = 26

/** What's drawn between two pictures of the camera: it glides after the hand, at the screen's own pace. */
export class Ease {
  at: Point

  constructor(at: Point) {
    this.at = at
  }

  next(to: Point, ms: number): Point {
    const share = 1 - Math.exp(-ms / CATCH_UP_MS)
    const { x, y } = this.at
    return (this.at = { x: x + (to.x - x) * share, y: y + (to.y - y) * share })
  }
}

/** A sign that has to be seen this many times in a row, to start and to end. */
export class Firm {
  on = false
  private against = 0
  private times: number

  constructor(times: number) {
    this.times = times
  }

  next(seen: boolean): boolean {
    this.against = seen === this.on ? 0 : this.against + 1
    if (this.against >= this.times) {
      this.on = seen
      this.against = 0
    }
    return this.on
  }
}

const DRAG_PX = 34
export const LONG_MS = 650

/** A pinch, from closing to opening: a click unless it moves, and a right click when it lasts. */
export class Pinch {
  readonly at: Point
  readonly ms: number
  private dragged = false

  constructor(at: Point, ms: number) {
    this.at = at
    this.ms = ms
  }

  /** Whether it's dragging by now. */
  move({ x, y }: Point): boolean {
    this.dragged ||= Math.hypot(x - this.at.x, y - this.at.y) > DRAG_PX
    return this.dragged
  }

  end(ms: number): 'once' | 'right' | null {
    if (this.dragged) return null
    return ms - this.ms < LONG_MS ? 'once' : 'right'
  }
}

// In palms, as the camera sees it. On the screens the same few centimeters can be a whole monitor.
const NEAR = 2
const APART = 3.6

/** Two pinches on nothing of hers: pulled apart they open the workshop, pushed together they put it away. */
export class Stretch {
  private readonly to: 'open' | 'close'
  private over = false

  private constructor(to: 'open' | 'close') {
    this.to = to
  }

  /** `gap`: how far they're `apart`. Null: they're meant for something else. */
  static from(gap: number, open: boolean): Stretch | null {
    if (open) return gap > NEAR ? new Stretch('close') : null
    return gap < NEAR ? new Stretch('open') : null
  }

  next(gap: number): 'open' | 'close' | null {
    if (this.over || (this.to === 'open' ? gap < APART : gap > NEAR)) return null
    this.over = true
    return this.to
  }
}

const SWEEP_MS = 130
const SWEEP_FAR = 0.28 // heights of the picture, about 13 cm at arm's length
const SWEEP_SPEED = 0.0021 // of those per ms: more than a meter a second
const SWEEP_AGAIN_MS = 500

/** A quick, long movement of a flat hand, as if to clear a table. */
export class Sweep {
  private trail: [ms: number, at: Point][] = []
  private rests = 0

  /** Whether it is one. `at` is in heights of the picture, so it doesn't depend on how many screens there are. */
  next(flat: boolean, at: Point, ms: number): boolean {
    this.trail = flat && ms >= this.rests ? [...this.trail, [ms, at]] : []
    while (this.trail.length > 4 && ms - this.trail[1][0] >= SWEEP_MS) this.trail.shift()
    if (this.trail.length < 4) return false
    const [from, start] = this.trail[0]
    const far = Math.hypot(at.x - start.x, at.y - start.y)
    const longest = Math.max(
      ...this.trail
        .slice(1)
        .map(([, p], i) => Math.hypot(p.x - this.trail[i][1].x, p.y - this.trail[i][1].y)),
    )
    const took = ms - from
    // One great leap is the tracker's mistake, not a movement.
    if (far < SWEEP_FAR || far / took < SWEEP_SPEED || longest > far * 0.6) return false
    this.rests = ms + SWEEP_AGAIN_MS
    this.trail = []
    return true
  }
}

export type Side =
  'full' | 'left' | 'right' | 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right'

const SNAP_PX = 40
const BETWEEN_PX = 24 // where another screen goes on, the edge is there to be crossed
const CORNER_PX = 170
const STAYS_MS = 130

function sideAt(at: Point, s: Screen, screens: Screen[]): Side | null {
  const goesOn = (x: number, y: number) =>
    screens.some(
      (o) => o !== s && x >= o.left && x < o.left + o.width && y >= o.top && y < o.top + o.height,
    )
  const reachOf = (x: number, y: number) => (goesOn(x, y) ? BETWEEN_PX : SNAP_PX)
  const [right, bottom] = [s.left + s.width, s.top + s.height]
  const side =
    at.x < s.left + reachOf(s.left - 1, at.y)
      ? 'left'
      : at.x > right - reachOf(right + 1, at.y)
        ? 'right'
        : null
  if (side && at.y < s.top + CORNER_PX) return `top-${side}`
  if (side && at.y > bottom - CORNER_PX) return `bottom-${side}`
  if (side) return side
  return at.y < s.top + reachOf(at.x, s.top - 1) ? 'full' : null
}

/** Where a carried window would snap to if it was let go here. */
export class Snap {
  private last: { to: Side; screen: Screen; ms: number } | null = null

  next(at: Point, screens: Screen[], ms: number): { to: Side; screen: Screen } | null {
    const screen = screenAt(at, screens)
    const to = sideAt(at, screen, screens)
    if (!to) return (this.last = null)
    if (this.last?.to !== to || this.last.screen !== screen) this.last = { to, screen, ms }
    return ms - this.last.ms >= STAYS_MS ? this.last : null
  }
}

export function snapArea(to: Side, { left, top, width, height }: Screen): Area {
  if (to === 'full') return { left, top, width, height }
  const [half, low] = [width / 2, height / 2]
  return {
    left: to.endsWith('right') ? left + half : left,
    top: to.startsWith('bottom') ? top + low : top,
    width: half,
    height: to.includes('-') ? low : height,
  }
}

/** Which of the two places each found hand belongs to: the one it's nearest to. A new hand gets what's free. */
export function sameHands(before: (Point | null)[], found: Point[]): number[] {
  const away = (slot: number, at: Point) => {
    const was = before[slot]
    return was ? Math.hypot(was.x - at.x, was.y - at.y) : 2 // farther than anything in the picture
  }
  if (found.length === 0) return []
  if (found.length === 1) return [away(0, found[0]) <= away(1, found[0]) ? 0 : 1]
  const straight = away(0, found[0]) + away(1, found[1])
  return straight <= away(1, found[0]) + away(0, found[1]) ? [0, 1] : [1, 0]
}

/** Something held with one hand, or pulled at with two. */
export class Grip {
  area: Area
  private from: Point[]
  private start: Area

  constructor(area: Area, hands: Point[]) {
    this.area = area
    this.start = area
    this.from = hands
  }

  move(hands: Point[]): Area {
    if (hands.length !== this.from.length) {
      // A hand joined or let go: go on from here, or it would jump.
      this.start = this.area
      this.from = hands
      return this.area
    }
    const middle = (all: Point[]) => ({
      x: all.reduce((sum, p) => sum + p.x, 0) / all.length,
      y: all.reduce((sum, p) => sum + p.y, 0) / all.length,
    })
    const apart = ([a, b]: Point[]) => (b ? Math.max(40, Math.hypot(a.x - b.x, a.y - b.y)) : 1)
    const size = apart(hands) / apart(this.from)
    const [was, now] = [middle(this.from), middle(hands)]
    return (this.area = {
      left: now.x + (this.start.left - was.x) * size,
      top: now.y + (this.start.top - was.y) * size,
      width: this.start.width * size,
      height: this.start.height * size,
    })
  }
}
