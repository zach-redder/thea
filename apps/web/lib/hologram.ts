/** What floats around THEA's orb on the PC: what becomes an instrument, for how long, and where it goes. */

import type { LiveEvent } from '@/lib/live'
import type { Part } from '@/lib/model'

export type Screen = { left: number; top: number; width: number; height: number; main: boolean }
export type Point = { x: number; y: number }
export type Size = { width: number; height: number }

/** What a tool's answer looks like (services/agent/src/thea_agent/tools/views.py). Celsius and km/h. */
export type View =
  | {
      kind: 'weather'
      place: string
      temperature: number
      code: number
      text: string
      wind: number
      hours: number[]
      days: { day: string; code: number; high: number; low: number; rain: number | null }[]
    }
  | {
      kind: 'agenda'
      events: { title: string; start: string; end: string; allDay: boolean }[]
    }
  | { kind: 'music'; title: string; by: string }
  | {
      kind: 'sheet'
      title: string
      look: 'facts' | 'steps' | 'bars'
      rows: { label: string; value: string; amount: number | null }[]
    }
  | { kind: 'instrument'; name: 'day' | 'tasks' | 'focus' | 'habits' | 'pc' | 'pc_model' }
  | { kind: 'model'; title: string; parts: Part[] }
  | WorkshopView

export type WorkshopRow = {
  label: string
  value: string
  at: string | null
  /** Has a workshop of its own. */
  topic: string | null
  /** Can be opened on the PC. */
  opens: string | null
}
export type Trend = {
  value: number
  previous: number | null
  unit: string | null
  how: 'average' | 'total' | 'latest'
  since: string
  points: (number | null)[]
}
export type Panel = {
  id: string
  title: string
  look: 'facts' | 'list' | 'tiles' | 'trend'
  rows: WorkshopRow[]
  trend: Trend | null
}
/** Everything about one thing, spread out (services/agent: runtime/workshop.py). */
export type WorkshopView = {
  kind: 'workshop'
  topic: string | null
  title: string
  panels: Panel[]
  /** Joins what's up already. */
  more: boolean
  closed: boolean
}

export type Shape =
  | View
  | { kind: 'words'; title: string | null; text: string }
  | { kind: 'alert'; title: string; text: string; urgent: boolean }
  | { kind: 'reminder'; id: number; text: string }
  | { kind: 'saved'; title: string; text: string }
  | { kind: 'offer'; name: string; text: string }
  | { kind: 'protocols' }
  | { kind: 'job'; id: string }

export type Item = {
  id: string
  /** Two of the same key don't stand side by side: the new one replaces the old. */
  key: string
  shape: Shape
  born: number
  /** When it folds away by itself. Null: when he says so. */
  until: number | null
  /** Where he put it. Then it stays. */
  at?: Point
}

const SAME_WORDS_MS = 30_000
const MOST = 4
const MARGIN = 20
const GAP = 26
const FROM_ORB = 172 // clear of the controls around it
const ORB_CLEAR = 90
const HOME = { x: 156, y: 156 } // from the bottom right corner
const LOOK_MS = 20_000 // for an instrument
const SAVED_MS = 5_500
const OFFER_MS = 120_000 // as long as a yes counts (the agent's runtime/offers.py)

const CUT = 60 // a note only carries the beginning of a long text

let made = 0

const plain = (text: string) => text.toLowerCase().replace(/\s+/g, ' ').trim()

const alike = (a: string, b: string) =>
  a === b || (Math.min(a.length, b.length) >= CUT && a.slice(0, CUT) === b.slice(0, CUT))

/** Long enough to read it twice. */
/** How often the rest hears where something is that goes with the mouse. */
export const FOLLOW_MS = 80
export const staysFor = (text: string): number =>
  Math.min(30_000, 5_000 + text.split(/\s+/).length * 420)

function item(shape: Shape, key: string, now: number, stays: number | null): Item {
  return { id: `h${made++}`, key, shape, born: now, until: stays === null ? null : now + stays }
}

export function show(
  view: Exclude<Shape, { kind: 'words' | 'alert' | 'reminder' | 'saved' | 'offer' }>,
  now: number,
): Item {
  const key =
    view.kind === 'instrument'
      ? view.name
      : view.kind === 'job'
        ? `job-${view.id}`
        : view.kind === 'model'
          ? `model-${view.title}`
          : view.kind
  // Steps are for working through, models for playing with.
  const waits =
    (view.kind === 'sheet' && view.look === 'steps') ||
    view.kind === 'model' ||
    (view.kind === 'instrument' && view.name === 'pc_model')
  return item(view, key, now, waits ? null : LOOK_MS)
}

export function fromNote(
  note: { title: string; body: string; tag: string },
  now: number,
): Item | null {
  const { title, body, tag } = note
  if (tag.startsWith('approval-')) return null
  const reminder = /^reminder-(\d+)$/.exec(tag)
  if (reminder)
    return item({ kind: 'reminder', id: Number(reminder[1]), text: body }, tag, now, null)
  if (tag.startsWith('go-') || tag.startsWith('soon-')) {
    const urgent = tag.startsWith('go-')
    return item({ kind: 'alert', title, text: body, urgent }, tag, now, null)
  }
  const named = title && title !== 'THEA' ? title : null
  return item({ kind: 'words', title: named, text: body }, `w${made}`, now, staysFor(body))
}

export function fromLive(event: LiveEvent, now: number): Item | null {
  if (event.type === 'show') return event.view.kind === 'workshop' ? null : show(event.view, now)
  if (event.type === 'remark' && event.offer)
    return item({ kind: 'offer', name: event.offer, text: event.text }, 'offer', now, OFFER_MS)
  if (event.type === 'remark')
    return fromNote({ title: 'THEA', body: event.text, tag: 'remark' }, now)
  if (event.type === 'changed' && event.title)
    return item(
      { kind: 'saved', title: event.title, text: event.detail ?? '' },
      `s${made}`,
      now,
      SAVED_MS,
    )
  return null
}

export function add(items: Item[], next: Item, now: number): Item[] {
  // What she says aloud also arrives as a remark, and the other way around.
  if (next.shape.kind === 'words') {
    const said = plain(next.shape.text)
    const again = items.some(
      (i) =>
        (i.shape.kind === 'words' || i.shape.kind === 'offer') &&
        alike(plain(i.shape.text), said) &&
        now - i.born < SAME_WORDS_MS,
    )
    if (again) return items
  }
  const same = items.find((i) => i.key === next.key)
  const rest = items.filter((i) => i !== same)
  const all = [...rest, same?.at ? { ...next, at: same.at } : next]
  const passing = all.filter((i) => !i.at && i.until !== null)
  const drop = new Set(passing.slice(0, Math.max(0, passing.length - MOST)))
  return all.filter((i) => !drop.has(i))
}

/** Without what has had its time. `watched` is what he has the pointer on. */
export function expire(items: Item[], now: number, watched: string | null): Item[] {
  const left = items.filter((i) => i.at || i.until === null || now < i.until || i.id === watched)
  return left.length === items.length ? items : left
}

const within = (at: Point, s: Screen) =>
  at.x >= s.left && at.x < s.left + s.width && at.y >= s.top && at.y < s.top + s.height

const clamp = (value: number, low: number, high: number) =>
  Math.max(low, Math.min(Math.max(low, high), value))

const nearest = (at: Point, s: Screen): Point => ({
  x: clamp(at.x, s.left, s.left + s.width),
  y: clamp(at.y, s.top, s.top + s.height),
})

/** The screen a point is on, or the nearest one. */
export function screenAt(at: Point, screens: Screen[]): Screen {
  const away = (s: Screen) => {
    const near = nearest(at, s)
    return Math.hypot(near.x - at.x, near.y - at.y)
  }
  return screens.find((s) => within(at, s)) ?? [...screens].sort((a, b) => away(a) - away(b))[0]
}

/** Where the orb goes: where it was left, if that's still on a screen, or the corner of the main one. */
export function home(left: Point | null, screens: Screen[]): Point {
  const main = screens.find((s) => s.main) ?? screens[0]
  if (!left) return { x: main.left + main.width - HOME.x, y: main.top + main.height - HOME.y }
  const s = screenAt(left, screens)
  return {
    x: clamp(left.x, s.left + ORB_CLEAR, s.left + s.width - ORB_CLEAR),
    y: clamp(left.y, s.top + ORB_CLEAR, s.top + s.height - ORB_CLEAR),
  }
}

/** Which side of the orb has room: 1 is right. */
export const roomySide = (orb: Point, screen: Screen): 1 | -1 =>
  orb.x > screen.left + screen.width / 2 ? -1 : 1

/** Top left corners for things of these sizes: a column beside the orb, and another when it's full. */
export function arrange(sizes: Size[], orb: Point, screen: Screen): Point[] {
  const side = roomySide(orb, screen)
  const top = screen.top + MARGIN
  const bottom = screen.top + screen.height - MARGIN
  const columns: { size: Size; index: number }[][] = [[]]
  let used = 0
  sizes.forEach((size, index) => {
    if (used > 0 && used + size.height > bottom - top) {
      columns.push([])
      used = 0
    }
    columns[columns.length - 1].push({ size, index })
    used += size.height + GAP
  })
  const places: Point[] = []
  let edge = orb.x + side * FROM_ORB
  for (const column of columns) {
    const width = Math.max(0, ...column.map((c) => c.size.width))
    const height = column.reduce((sum, c) => sum + c.size.height + GAP, -GAP)
    let y = clamp(orb.y - height / 2, top, bottom - height)
    for (const { size, index } of column) {
      const x = side === 1 ? edge : edge - size.width
      places[index] = { x: clamp(x, screen.left, screen.left + screen.width - size.width), y }
      y += size.height + GAP
    }
    edge += side * (width + GAP)
  }
  return places
}

/** The workshop after one more message about it. Null: put away. */
export function bench(now: WorkshopView | null, next: WorkshopView): WorkshopView | null {
  if (next.closed) return null
  if (!next.more) return next
  if (!now || now.topic !== next.topic) return now // too late: it's gone, or about something else
  const fresh = next.panels.filter((p) => !now.panels.some((had) => had.id === p.id))
  return { ...now, panels: [...now.panels, ...fresh] }
}

const EDGE = 36 // from the edge of a screen
const HEAD = 150 // for the title, on the main screen
const ORB_ROOM = 130

/** Top left corners for the workshop's panels: in columns over every screen, the middle of the main one first. */
export function spread(sizes: Size[], screens: Screen[], orb: Point): Point[] {
  const wide = Math.max(1, ...sizes.map((s) => s.width))
  const columns = screens.flatMap((s) => {
    const count = Math.max(1, Math.floor((s.width - 2 * EDGE + GAP) / (wide + GAP)))
    const left = s.left + (s.width - count * (wide + GAP) + GAP) / 2
    return Array.from({ length: count }, (_, i) => {
      const x = left + i * (wide + GAP)
      let [top, bottom] = [s.top + (s.main ? HEAD : EDGE), s.top + s.height - EDGE]
      const above = within(orb, s) && x < orb.x + ORB_ROOM && x + wide > orb.x - ORB_ROOM
      if (above && orb.y > s.top + s.height / 2) bottom = Math.min(bottom, orb.y - ORB_ROOM)
      else if (above) top = Math.max(top, orb.y + ORB_ROOM)
      const off = Math.abs(x + wide / 2 - (s.left + s.width / 2)) / s.width
      return { x, top, bottom, order: (s.main ? 0 : 1) + off, used: 0, held: [] as number[] }
    })
  })
  sizes.forEach((size, index) => {
    // The emptiest column that has room; among equals the one nearest to the middle.
    const load = (c: (typeof columns)[0]) => {
      const room = c.bottom - c.top
      return (c.used + size.height > room ? 10 : 0) + c.used / room + c.order / 100
    }
    const column = columns.reduce((best, c) => (load(c) < load(best) ? c : best))
    column.held.push(index)
    column.used += size.height + GAP
  })
  const places: Point[] = []
  for (const c of columns) {
    let y = c.top + Math.max(0, c.bottom - c.top - c.used + GAP) / 3
    for (const index of c.held) {
      places[index] = { x: c.x + (wide - sizes[index].width) / 2, y }
      y += sizes[index].height + GAP
    }
  }
  return places
}

export type Step = [ms: number, at: Point]

const THROW_MS = 90 // how much of the movement counts as the throw

/** How fast it was going when it was let go, in pixels per ms. */
export function speedOf(path: Step[], [now, to]: Step): Point {
  const recent = path.findIndex(([ms]) => now - ms < THROW_MS)
  if (recent < 0) return { x: 0, y: 0 }
  // Few events can be left of a fast throw; the one before still says where it came from.
  const [ms, from] = path[recent === path.length - 1 ? Math.max(0, recent - 1) : recent]
  const took = Math.max(16, now - ms)
  return { x: (to.x - from.x) / took, y: (to.y - from.y) / took }
}

export const LARGEST = 2
const SMALLEST = 0.6
/** So small it's only a reminder that it's there. A tap brings it back. */
export const MINI = 0.28

/** The size something ends up with when he lets go of it at this one. */
export const settled = (scale: number): number =>
  scale < 0.5 ? MINI : Math.max(SMALLEST, Math.min(LARGEST, scale))

/** One notch of the wheel. */
export function notch(scale: number, up: boolean): number {
  if (scale < 0.5) return up ? SMALLEST : MINI
  const next = up ? scale * 1.08 : scale / 1.08
  return next < SMALLEST * 0.99
    ? scale > SMALLEST * 1.01
      ? SMALLEST
      : MINI
    : Math.min(LARGEST, next)
}

/** Whether a sweeping hand takes it along: only what would go away by itself. */
export const sweepable = ({ at, until, shape }: Item): boolean =>
  !at && until !== null && shape.kind !== 'job' && !(shape.kind === 'alert' && shape.urgent)

/** Where something goes that gets another size: its middle stays, unless that would push it off its screen. */
export function regrown(at: Point, was: Size, will: Size, screens: Screen[]): Point {
  const middle = { x: at.x + was.width / 2, y: at.y + was.height / 2 }
  const s = screenAt(middle, screens)
  return {
    x: clamp(middle.x - will.width / 2, s.left, s.left + s.width - will.width),
    y: clamp(middle.y - will.height / 2, s.top, s.top + s.height - will.height),
  }
}
