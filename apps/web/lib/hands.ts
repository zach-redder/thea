/**
 * His hands in front of the camera, as something to hold things with. Only numbers: finding the hands in the picture is
 * MediaPipe's job (components/hologram/hands.tsx), and the picture never leaves that component.
 */

import type { Point } from '@/lib/hologram'

export type Mark = { x: number; y: number }
export type Area = { left: number; top: number; width: number; height: number }

// MediaPipe's numbers for the points of a hand.
const [WRIST, THUMB, FOREFINGER, FIRST_KNUCKLE, MIDDLE_KNUCKLE, LAST_KNUCKLE] = [0, 4, 8, 5, 9, 17]
const CLOSED = 0.3
const OPEN = 0.55
// The part of the picture that covers all the screens: a hand at the very edge is only half seen.
const EDGE = { left: 0.15, right: 0.85, top: 0.15, bottom: 0.75 }

const between = (a: Mark, b: Mark, aspect: number) => Math.hypot((a.x - b.x) * aspect, a.y - b.y)

/** Where a hand is (0..1, as in a mirror), and how far thumb and forefinger are apart, in palms. */
export function readHand(marks: Mark[], aspect: number): { at: Point; open: number } {
  const [thumb, finger] = [marks[THUMB], marks[FOREFINGER]]
  // A hand that points at the camera looks short, one on its side looks narrow: the longer one is right.
  const palm = Math.max(
    between(marks[WRIST], marks[MIDDLE_KNUCKLE], aspect),
    between(marks[FIRST_KNUCKLE], marks[LAST_KNUCKLE], aspect) * 1.3,
    1e-6,
  )
  return {
    at: { x: 1 - (thumb.x + finger.x) / 2, y: (thumb.y + finger.y) / 2 },
    open: between(thumb, finger, aspect) / palm,
  }
}

/** Whether it holds something now. Letting go takes more than it took to take hold. */
export const closes = (holding: boolean, open: number): boolean => open < (holding ? OPEN : CLOSED)

/** From a place in the picture to one on the screens. */
export function reach(at: Point, all: Area): Point {
  const part = (value: number, low: number, high: number) =>
    Math.max(0, Math.min(1, (value - low) / (high - low)))
  return {
    x: all.left + part(at.x, EDGE.left, EDGE.right) * all.width,
    y: all.top + part(at.y, EDGE.top, EDGE.bottom) * all.height,
  }
}

const REST_HZ = 1
const PER_SPEED = 0.006 // Hz for every pixel a second

/** Takes the tremble out of a hand that's still without lagging behind one that moves (a One Euro filter). */
export class Steady {
  private last: { at: Point; speed: Point; ms: number } | null = null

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
