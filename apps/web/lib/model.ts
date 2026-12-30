/**
 * Models that hang in the air, made of simple shapes (the agent's tools/views.py). Only arithmetic: what's drawn is in
 * components/hologram/model.tsx. Light adds up in a hologram, so nothing has to be sorted or hidden.
 */

import type { Point } from './hologram.ts'

export type V3 = [number, number, number]
export type Part = {
  name: string
  shape: 'box' | 'cylinder' | 'cone' | 'ball' | 'ring'
  /** Width, height and depth. A ring lies flat: across, thick, thick. */
  size: V3
  /** Its middle; y is up. */
  at: V3
  /** Degrees around x, y and z. */
  tilt: V3
  /** So many of them, evenly around the upright axis. */
  repeat: number
  note: string
  /** 0 to 1: how hard it's working. Only what the page builds itself has it. */
  load?: number
}
/** One thing to draw. */
export type Piece = {
  part: number
  middle: V3
  /** How far it goes from its place when the model is taken apart. */
  away: V3
  lines: V3[][]
  faces: V3[][]
}
export type Look = {
  yaw: number
  pitch: number
  /** 0 is whole, 1 is apart. */
  open: number
  /** Of the square it's drawn in. */
  size: number
}

const ROUND = 24
const range = (n: number) => Array.from({ length: n }, (_, i) => i)
const circle = (n: number, r: V3, y: number): V3[] =>
  range(n + 1).map((i) => {
    const a = (i / n) * 2 * Math.PI
    return [Math.cos(a) * r[0], y, Math.sin(a) * r[2]]
  })

/** A shape around the origin: what's drawn as light, and what's faintly filled. */
function outline(shape: Part['shape'], size: V3): { lines: V3[][]; faces: V3[][] } {
  const r: V3 = [size[0] / 2, size[1] / 2, size[2] / 2]
  if (shape === 'box') {
    const c = range(8).map((i): V3 => [
      i & 1 ? r[0] : -r[0],
      i & 2 ? r[1] : -r[1],
      i & 4 ? r[2] : -r[2],
    ])
    const faces = [
      [0, 1, 3, 2],
      [4, 5, 7, 6],
      [0, 1, 5, 4],
      [2, 3, 7, 6],
      [0, 2, 6, 4],
      [1, 3, 7, 5],
    ].map((f) => f.map((i) => c[i]))
    const sides = [0, 1, 2, 3].map((i) => [c[[0, 1, 3, 2][i]], c[[4, 5, 7, 6][i]]])
    return { faces, lines: [[...faces[0], c[0]], [...faces[1], c[4]], ...sides] }
  }
  if (shape === 'cylinder' || shape === 'cone') {
    const base = circle(ROUND, r, -r[1])
    const top: V3[] = shape === 'cone' ? base.map(() => [0, r[1], 0]) : circle(ROUND, r, r[1])
    const ribs = range(8).map((i) => [base[i * 3], top[i * 3]])
    const sides = range(8).map((i) => [base[i * 3], base[i * 3 + 3], top[i * 3 + 3], top[i * 3]])
    const rims = shape === 'cone' ? [base] : [base, top]
    return { lines: [...rims, ...ribs], faces: [...rims, ...sides] }
  }
  if (shape === 'ball') {
    const across = [-0.6, 0, 0.6].map((h) => {
      const w = Math.sqrt(1 - h * h)
      return circle(ROUND, [r[0] * w, 0, r[2] * w], h * r[1])
    })
    const around = range(4).map((i) => {
      const a = (i / 4) * Math.PI
      return circle(ROUND, [1, 0, 1], 0).map(([c, , s]): V3 => [
        c * Math.cos(a) * r[0],
        s * r[1],
        c * Math.sin(a) * r[2],
      ])
    })
    return { lines: [...across, ...around], faces: [around[0], around[2]] }
  }
  // A ring: circles along it, and small ones around it.
  const thick = Math.min(r[1], r[0])
  const along = [
    circle(ROUND, [r[0], 0, r[0]], 0),
    circle(ROUND, [Math.max(0, r[0] - 2 * thick), 0, Math.max(0, r[0] - 2 * thick)], 0),
    circle(ROUND, [r[0] - thick, 0, r[0] - thick], thick),
    circle(ROUND, [r[0] - thick, 0, r[0] - thick], -thick),
  ]
  const hoops = range(8).map((i) => {
    const a = (i / 8) * 2 * Math.PI
    return range(9).map((k): V3 => {
      const b = (k / 8) * 2 * Math.PI
      const out = r[0] - thick + Math.cos(b) * thick
      return [Math.cos(a) * out, Math.sin(b) * thick, Math.sin(a) * out]
    })
  })
  return { lines: [...along, ...hoops], faces: hoops }
}

function turned([x, y, z]: V3, [ax, ay, az]: V3): V3 {
  ;[y, z] = [y * Math.cos(ax) - z * Math.sin(ax), y * Math.sin(ax) + z * Math.cos(ax)]
  ;[x, z] = [x * Math.cos(ay) + z * Math.sin(ay), -x * Math.sin(ay) + z * Math.cos(ay)]
  ;[x, y] = [x * Math.cos(az) - y * Math.sin(az), x * Math.sin(az) + y * Math.cos(az)]
  return [x, y, z]
}

const SIDEWAYS = 0.75 // how far parts at the side go out, in their own distance
const GAP = 0.34 // between those that sit on the axis
const ROW = 1.1 // all those gaps together, at most

export function build(parts: Part[]): Piece[] {
  const pieces = parts.flatMap((p, part) => {
    const { lines, faces } = outline(p.shape, p.size)
    const tilt = p.tilt.map((d) => (d * Math.PI) / 180) as V3
    return range(p.repeat).map((i) => {
      const round: V3 = [0, (i / p.repeat) * 2 * Math.PI, 0]
      const place = (v: V3) => {
        const t = turned(v, tilt)
        return turned([t[0] + p.at[0], t[1] + p.at[1], t[2] + p.at[2]], round)
      }
      const all = (list: V3[][]) => list.map((line) => line.map(place))
      return { part, middle: place([0, 0, 0]), lines: all(lines), faces: all(faces) }
    })
  })
  // To a size of 1 around the origin.
  const points = pieces.flatMap((p) => p.lines.flat())
  const side = (i: number, of: (...n: number[]) => number) =>
    points.reduce((best, v) => of(best, v[i]), points[0][i])
  const center = [0, 1, 2].map((i) => {
    const [low, high] = [side(i, Math.min), side(i, Math.max)]
    // It turns around its own upright axis, even if more sticks out on one side.
    return i !== 1 && low < 0 && high > 0 ? 0 : (low + high) / 2
  })
  const far = points.reduce(
    (most, v) => Math.max(most, Math.hypot(...v.map((n, i) => n - center[i]))),
    1e-9,
  )
  const fit = (v: V3) => v.map((n, i) => (n - center[i]) / far) as V3
  const fitted = pieces.map((p) => ({
    ...p,
    middle: fit(p.middle),
    lines: p.lines.map((l) => l.map(fit)),
    faces: p.faces.map((f) => f.map(fit)),
  }))
  // What sits around the axis moves outwards; what sits on it, maybe one inside the other, forms a column.
  const axial = (p: { middle: V3 }) => Math.hypot(p.middle[0], p.middle[2]) < 0.08
  const column = [...new Set(fitted.filter(axial).map((p) => p.part))].sort((a, b) => {
    const [ya, yb] = [a, b].map((part) => fitted.find((p) => p.part === part)!.middle[1])
    return ya - yb || b - a
  })
  const gap = Math.min(GAP, ROW / Math.max(1, column.length - 1))
  return fitted.map((p) => {
    const [x, y, z] = p.middle
    const i = column.indexOf(p.part)
    const away: V3 =
      axial(p) && i >= 0
        ? [0, y * 0.4 + (i - (column.length - 1) / 2) * gap, 0]
        : [x * SIDEWAYS, y * 0.4, z * SIDEWAYS]
    return { ...p, away }
  })
}

/** How far a model is taken apart at this size: it opens while it grows. */
export const opening = (scale: number): number => Math.max(0, Math.min(1, (scale - 1.15) / 0.7))

const CAMERA = 3.4 // how far away the eye is
const FILLS = 0.42 // of the square, for a model of size 1

export function project(v: V3, { yaw, pitch, open, size }: Look): Point & { near: number } {
  const [x, y, z] = turned(v, [0, yaw, 0])
  const [, up, front] = turned([x, y, z], [pitch, 0, 0])
  const near = CAMERA / (CAMERA - front)
  // Apart it needs more room.
  const scale = size * FILLS * near * (1 - 0.4 * open)
  return { x: size / 2 + x * scale, y: size / 2 - up * scale, near }
}

export const moved = (v: V3, by: V3, open: number): V3 => [
  v[0] + by[0] * open,
  v[1] + by[1] * open,
  v[2] + by[2] * open,
]

/** The outline of some points, counterclockwise. */
function hull(points: Point[]): Point[] {
  const sorted = [...points].sort((a, b) => a.x - b.x || a.y - b.y)
  const cross = (o: Point, a: Point, b: Point) =>
    (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x)
  const half = (list: Point[]) => {
    const out: Point[] = []
    for (const p of list) {
      while (out.length > 1 && cross(out[out.length - 2], out[out.length - 1], p) <= 0) out.pop()
      out.push(p)
    }
    return out.slice(0, -1)
  }
  return [...half(sorted), ...half(sorted.reverse())]
}

/** Which part is under a point: of several the smallest, or the big ones would hide the rest. */
export function pick(model: Piece[], at: Point, look: Look): number | null {
  let best: { part: number; area: number } | null = null
  for (const piece of model) {
    const shape = hull(
      piece.lines.flatMap((l) => l.map((v) => project(moved(v, piece.away, look.open), look))),
    )
    let [inside, area] = [shape.length > 2, 0]
    shape.forEach((a, i) => {
      const b = shape[(i + 1) % shape.length]
      if ((b.x - a.x) * (at.y - a.y) - (b.y - a.y) * (at.x - a.x) < 0) inside = false
      area += (a.x * b.y - b.x * a.y) / 2
    })
    if (inside && (!best || area < best.area)) best = { part: piece.part, area }
  }
  return best?.part ?? null
}

const PER_PX = 0.0075 // radians
const IDLE = 0.00016 // radians per ms: never quite still
const SPINS_MS = 900
const TILTED = 1.25

/** What a model stands on: a hand turns it, and it spins on. */
export class Turntable {
  yaw = 0.6
  pitch = 0.35
  private speed = IDLE
  private held = false

  hold(): void {
    this.held = true
    this.speed = 0
  }

  /** The hand moved this far, in pixels. */
  turn(x: number, y: number, ms: number): void {
    this.yaw += x * PER_PX
    this.pitch = Math.max(-TILTED, Math.min(TILTED, this.pitch + y * PER_PX))
    this.speed += ((x * PER_PX) / Math.max(1, ms) - this.speed) * 0.4
  }

  release(): void {
    this.held = false
  }

  step(ms: number): void {
    if (this.held) {
      this.speed *= Math.exp(-ms / 80) // held still before letting go: it stays
      return
    }
    const rest = this.speed < 0 ? -IDLE : IDLE
    this.speed = rest + (this.speed - rest) * Math.exp(-ms / SPINS_MS)
    this.yaw += this.speed * ms
  }
}
