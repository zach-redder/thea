/** The menu under the middle mouse button: which way is which option, and where it opens. */

import type { Point, Screen } from '@/lib/hologram'

const MIDDLE = 30 // let go in here and nothing happens
export const INNER = 86
export const OUTER = 170
export const RIM = OUTER + 46 // with the text underneath
const GAP = 5 // between two pieces, in pixels

/** Which of `count` options lies that way: 0 is straight up, then with the clock. Null: none yet. */
export function aimed(from: Point, to: Point, count: number): number | null {
  const [x, y] = [to.x - from.x, to.y - from.y]
  if (Math.hypot(x, y) < MIDDLE) return null
  const turn = Math.atan2(x, -y) / (2 * Math.PI)
  return ((Math.round(turn * count) % count) + count) % count
}

/** Where its middle goes. The directions still count from where the button went down. */
export function wheelAt(press: Point, s: Screen): Point {
  const fit = (value: number, low: number, size: number) =>
    Math.max(low + RIM, Math.min(low + size - RIM, value))
  return { x: fit(press.x, s.left, s.width), y: fit(press.y, s.top, s.height) }
}

/** The middle of an option's piece, from the middle of the wheel. */
export function spot(index: number, count: number, reach = (INNER + OUTER) / 2): Point {
  const angle = (index / count) * 2 * Math.PI
  return { x: Math.sin(angle) * reach, y: -Math.cos(angle) * reach }
}

/** One piece of the ring as an SVG path around 0,0. */
export function wedge(index: number, count: number, inner = INNER, outer = OUTER): string {
  const at = (reach: number, side: 1 | -1) => {
    const half = Math.PI / count - GAP / 2 / reach // the gap is as wide inside as outside
    const angle = (index / count) * 2 * Math.PI + side * half
    return `${(Math.sin(angle) * reach).toFixed(2)} ${(-Math.cos(angle) * reach).toFixed(2)}`
  }
  return (
    `M${at(outer, -1)}A${outer} ${outer} 0 0 1 ${at(outer, 1)}` +
    `L${at(inner, 1)}A${inner} ${inner} 0 0 0 ${at(inner, -1)}Z`
  )
}
