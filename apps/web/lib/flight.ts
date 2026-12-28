/** What happens to something that's let go while it moves: it flies on, slows down, bounces off the edge or is gone. */

import { speedOf, type Point, type Screen, type Size, type Step } from './hologram.ts'

const SLOWS_MS = 320 // it still goes as far as its speed times this
const BOUNCE = 0.42 // of its speed, off the edge
const STILL = 0.02 // px per ms
const LEAVING = 2.2 // px per ms: what's going doesn't dawdle

export type Flight = {
  /** Top left corner. */
  at: Point
  /** Pixels per ms. */
  speed: Point
  /** Thrown so hard that it doesn't stop at the edge. */
  leaves: boolean
  over: false | 'lies' | 'gone'
}

const on = (x: number, y: number, screens: Screen[]) =>
  screens.some((s) => x >= s.left && x <= s.left + s.width && y >= s.top && y <= s.top + s.height)

export function launch(at: Point, speed: Point, size: Size, screens: Screen[]): Flight {
  const fast = Math.hypot(speed.x, speed.y)
  if (fast < STILL) return { at, speed: { x: 0, y: 0 }, leaves: false, over: 'lies' }
  const middle = { x: at.x + size.width / 2, y: at.y + size.height / 2 }
  const leaves = !on(middle.x + speed.x * SLOWS_MS, middle.y + speed.y * SLOWS_MS, screens)
  const push = leaves ? Math.max(1, LEAVING / fast) : 1
  return { at, speed: { x: speed.x * push, y: speed.y * push }, leaves, over: false }
}

const covers = (at: Point, size: Size, screens: Screen[]) =>
  screens.some(
    (s) =>
      at.x < s.left + s.width &&
      at.x + size.width > s.left &&
      at.y < s.top + s.height &&
      at.y + size.height > s.top,
  )

/** A little later. */
export function fly(flight: Flight, size: Size, screens: Screen[], ms: number): Flight {
  if (flight.over) return flight
  const { at, leaves } = flight
  const slower = leaves ? 1 : Math.exp(-ms / SLOWS_MS)
  const far = leaves ? ms : SLOWS_MS * (1 - slower)
  const speed = { x: flight.speed.x * slower, y: flight.speed.y * slower }
  const to = { x: at.x + flight.speed.x * far, y: at.y + flight.speed.y * far }
  if (leaves) return { at: to, speed, leaves, over: covers(to, size, screens) ? false : 'gone' }

  const middle = { x: at.x + size.width / 2, y: at.y + size.height / 2 }
  // The side that goes first mustn't leave the screens. Behind it may be another one, then it goes on.
  const front = {
    x: speed.x > 0 ? to.x + size.width : to.x,
    y: speed.y > 0 ? to.y + size.height : to.y,
  }
  if (!on(front.x, middle.y, screens)) {
    speed.x *= -BOUNCE
    to.x = at.x
  }
  if (!on(middle.x, front.y, screens)) {
    speed.y *= -BOUNCE
    to.y = at.y
  }
  const over = Math.hypot(speed.x, speed.y) < STILL ? 'lies' : false
  return { at: to, speed, leaves, over }
}

/** Its end, for who doesn't want to see it move. */
export function rests(flight: Flight, size: Size, screens: Screen[]): Flight {
  for (let i = 0; i < 1000 && !flight.over; i++) flight = fly(flight, size, screens, 16)
  return flight
}

const OPENS_MS = 110

/** The speed of a throw by hand. A hand slows down while it opens, so the fastest moment just before counts. */
export function thrown(path: Step[], now: number): Point {
  let best = { x: 0, y: 0 }
  path.forEach((step, i) => {
    if (i < 2 || now - step[0] > OPENS_MS) return
    const speed = speedOf(path.slice(0, i), step)
    if (Math.hypot(speed.x, speed.y) > Math.hypot(best.x, best.y)) best = speed
  })
  return best
}

/** Whether two things touch, and what the one that's hit gets of the other's speed. */
export function hits(a: Flight, size: Size, at: Point, other: Size): boolean {
  return (
    a.at.x < at.x + other.width &&
    a.at.x + size.width > at.x &&
    a.at.y < at.y + other.height &&
    a.at.y + size.height > at.y
  )
}
