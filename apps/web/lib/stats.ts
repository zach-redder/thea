import type { StatSeries } from './api-client.ts'

/** As many at once as can be told apart (`--color-series-1` to `-5`). */
export const MOST = 5
const OPENS_WITH = 3
const HEADROOM = 1.08
const WEEK = 7

export const AREAS: Record<string, string> = {
  sleep: 'Sleep',
  activity: 'Activity',
  body: 'Body',
  habits: 'Habits',
  calendar: 'Calendar',
  github: 'Code',
  thea: 'THEA',
}

export const keyOf = (s: Pick<StatSeries, 'area' | 'name'>) => `${s.area}/${s.name}`

const known = (s: StatSeries) => s.points.flatMap((p) => (p.value === null ? [] : [p.value]))

export type Scale = {
  /** `real`: in the unit itself. `usual`: percent of what's usual for each, so any two can share it. */
  kind: 'real' | 'usual'
  unit: string | null
  bottom: number
  top: number
  at: (series: StatSeries, value: number) => number
}

/** One scale for everything on the chart. Never two: where they cross would mean nothing. */
export function scaleFor(all: StatSeries[], style: 'line' | 'bar' = 'line'): Scale {
  const unit = all[0]?.unit ?? null
  const real = all.length < 2 || (unit !== null && all.every((s) => s.unit === unit))
  const usual = new Map(
    all.map((s) => {
      const values = known(s)
      return [keyOf(s), values.reduce((sum, v) => sum + v, 0) / (values.length || 1)]
    }),
  )
  const at = (s: StatSeries, value: number) => {
    if (real) return value
    const middle = usual.get(keyOf(s))
    return middle ? (value / middle) * 100 : 0
  }
  const drawn = all.flatMap((s) => known(s).map((v) => at(s, v)))
  const high = Math.max(0, ...drawn)
  const kind = real ? 'real' : 'usual'
  // A reading, like weight, never comes near zero: what matters is where it went.
  if (style === 'line' && all.length === 1 && all[0].how === 'latest' && drawn.length) {
    const low = Math.min(...drawn)
    const room = (high - low || Math.abs(high) * 0.02 || 1) * 0.15
    return { kind, unit, bottom: low - room, top: high + room, at }
  }
  return { kind, unit, bottom: 0, top: high * HEADROOM || 1, at }
}

/** Round numbers to mark on the scale, a handful at most. */
export function ticks(bottom: number, top: number): number[] {
  const rough = (top - bottom) / 3
  const power = 10 ** Math.floor(Math.log10(rough))
  const step = ([1, 2, 5, 10].find((n) => n * power >= rough) ?? 10) * power
  const from = Math.ceil(bottom / step)
  const count = Math.floor(top / step) - from + 1
  return Array.from({ length: count }, (_, i) => Number(((from + i) * step).toPrecision(6)))
}

/** One point for each seven days, back from today: what a day in them was like. */
export function weekly(series: StatSeries): StatSeries {
  const { points } = series
  const begin = points.length % WEEK
  const starts = [
    ...(begin ? [0] : []),
    ...Array.from({ length: Math.floor(points.length / WEEK) }, (_, i) => begin + i * WEEK),
  ]
  const weeks = starts.map((start, i) => {
    const values = points
      .slice(start, starts[i + 1])
      .flatMap((p) => (p.value === null ? [] : [p.value]))
    return {
      day: points[start].day,
      value: values.length ? values.reduce((sum, v) => sum + v, 0) / values.length : null,
    }
  })
  return { ...series, points: weeks }
}

/** Percent, against the same number of days before. Null: nothing to compare with. */
export function change({ value, previous }: Pick<StatSeries, 'value' | 'previous'>): number | null {
  return previous ? ((value - previous) / Math.abs(previous)) * 100 : null
}

export type Order = 'area' | 'change' | 'name'

export function sorted(all: StatSeries[], by: Order): StatSeries[] {
  if (by === 'name') return all.toSorted((a, b) => a.label.localeCompare(b.label))
  if (by === 'change') {
    const moved = (s: StatSeries) => Math.abs(change(s) ?? -1)
    return all.toSorted((a, b) => moved(b) - moved(a))
  }
  return all
}

/** What's on the chart and the colour each has. */
export type Shown = Record<string, number>

/** On or off the chart. The others keep their colour; when it's full the one that was there longest goes. */
export function toggled(shown: Shown, key: string): Shown {
  const rest = { ...shown }
  if (key in rest) {
    delete rest[key]
    return rest
  }
  const oldest = Object.keys(rest)[0]
  if (Object.keys(rest).length >= MOST) delete rest[oldest]
  const taken = Object.values(rest)
  const free = Array.from({ length: MOST }, (_, i) => i).find((i) => !taken.includes(i)) ?? 0
  return { ...rest, [key]: free }
}

/** What it opens with: one from each of the first parts of life. */
export function first(all: StatSeries[]): Shown {
  const one = all.filter((s, i) => all.findIndex((o) => o.area === s.area) === i)
  return one.slice(0, OPENS_WITH).reduce<Shown>((shown, s) => toggled(shown, keyOf(s)), {})
}
