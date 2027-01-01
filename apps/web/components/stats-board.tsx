'use client'

import Link from 'next/link'
import { useState } from 'react'

import { LoadGate } from '@/components/load-gate'
import { ProjectTiles } from '@/components/project-tiles'
import { Segments } from '@/components/segments'
import { Select } from '@/components/select'
import { amount, StatScope, Swatch, type Style } from '@/components/stat-scope'
import { theaApi, type StatRange, type StatSeries } from '@/lib/api-client'
import { formatDay } from '@/lib/dates'
import {
  AREAS,
  change,
  first,
  keyOf,
  sorted,
  toggled,
  weekly,
  type Order,
  type Shown,
} from '@/lib/stats'
import { useLoaded } from '@/lib/use-loaded'

const RANGES: { value: StatRange; label: string }[] = [
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
  { value: '90d', label: '90 days' },
  { value: '365d', label: 'A year' },
]
const ORDERS: { value: Order; label: string }[] = [
  { value: 'area', label: 'By area' },
  { value: 'change', label: 'Biggest change' },
  { value: 'name', label: 'By name' },
]
const STYLES: { value: Style; label: string }[] = [
  { value: 'line', label: 'Lines' },
  { value: 'bar', label: 'Bars' },
]
const LAYOUTS = [
  { value: 'one', label: 'Together' },
  { value: 'lanes', label: 'Apart' },
] as const
const EVERYTHING = 'all'
const HOW = { average: 'a day', total: 'in all', latest: 'latest' } as const
const DAILY_BARS = 31 // more days than this and a bar is a week

const color = (slot: number) => `var(--color-series-${slot + 1})`

/** Every number in one place: what's picked drawn over the same days, and the list to pick from. */
export function StatsBoard() {
  const [range, setRange] = useState<StatRange>('30d')
  const { data, state, error, busy, reload } = useLoaded(() => theaApi.stats(range), range)

  return (
    <section className="flex flex-col gap-6 pt-6">
      <header className="flex flex-wrap items-center justify-between gap-4 pr-14 lg:pr-0">
        <h1 className="text-3xl font-bold tracking-tight">Stats</h1>
        <Segments label="Time range" value={range} options={RANGES} onChange={setRange} />
      </header>
      {state !== 'ready' && <LoadGate state={state} error={error} onRetry={reload} />}
      {data && state !== 'unpaired' && data.items.length === 0 && (
        <div className="flex max-w-prose flex-col gap-2 text-muted">
          <p className="text-lg text-text">No numbers for this range yet.</p>
          <p>
            Check off a{' '}
            <Link href="/habits" className="font-semibold text-arc hover:underline">
              habit
            </Link>
            , connect GitHub or your calendar in{' '}
            <Link href="/settings#accounts" className="font-semibold text-arc hover:underline">
              Settings
            </Link>
            , or send sleep and steps from your phone.
          </p>
          <ProjectTiles className="frame mt-4 p-6 text-text" />
        </div>
      )}
      {data && state !== 'unpaired' && data.items.length > 0 && (
        <div
          className={`transition-opacity duration-200 ${busy ? 'opacity-50' : ''}`}
          aria-busy={busy}
        >
          <Console items={data.items} days={data.rangeDays} />
        </div>
      )}
    </section>
  )
}

function Console({ items, days }: { items: StatSeries[]; days: number }) {
  const [picked, setPicked] = useState<Shown | null>(null) // null: what it opens with
  const [area, setArea] = useState(EVERYTHING)
  const [order, setOrder] = useState<Order>('area')
  const [style, setStyle] = useState<Style>('line')
  const [layout, setLayout] = useState<(typeof LAYOUTS)[number]['value']>('one')

  const shown = picked ?? first(items)
  const areas = [...new Set(items.map((s) => s.area))]
  const inArea = items.filter((s) => area === EVERYTHING || s.area === area)
  const weeks = style === 'bar' && days > DAILY_BARS
  const channels = Object.entries(shown).flatMap(([key, slot]) => {
    const series = items.find((s) => keyOf(s) === key) // one may have nothing in this range
    return series ? [{ series: weeks ? weekly(series) : series, color: color(slot) }] : []
  })
  const mixed =
    layout === 'one' && new Set(channels.map((c) => c.series.unit ?? c.series.name)).size > 1

  function look(at: string) {
    setArea(at)
    setPicked(
      at === EVERYTHING
        ? null
        : items.filter((s) => s.area === at).reduce<Shown>((all, s) => toggled(all, keyOf(s)), {}),
    )
  }

  return (
    <div className="flex flex-col gap-5">
      <Segments
        label="Part of life"
        value={area}
        options={[
          { value: EVERYTHING, label: 'Everything' },
          ...areas.map((a) => ({ value: a, label: AREAS[a] ?? a })),
        ]}
        onChange={look}
      />
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1.9fr)_minmax(25rem,1fr)]">
        <div className="flex min-w-0 flex-col gap-5">
          <section aria-label="Chart" className="frame flex min-w-0 flex-col gap-6 p-5 sm:p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <ul aria-label="On the chart" className="flex flex-wrap gap-x-5 gap-y-1">
                {channels.map(({ series, color }) => (
                  <li key={keyOf(series)} className="flex items-center gap-2 text-sm">
                    <Swatch color={color} />
                    {series.label}
                  </li>
                ))}
              </ul>
              <div className="flex flex-wrap gap-2">
                <Segments label="Layout" value={layout} options={LAYOUTS} onChange={setLayout} />
                <Segments label="Drawn as" value={style} options={STYLES} onChange={setStyle} />
              </div>
            </div>
            {channels.length ? (
              <StatScope
                key={`${days}-${channels.map((c) => keyOf(c.series)).join()}`}
                channels={channels}
                style={style}
                lanes={layout === 'lanes'}
                weeks={weeks}
              />
            ) : (
              <p className="grid h-72 place-items-center text-muted xl:h-96">
                Pick something from the list to see it here.
              </p>
            )}
            {mixed && (
              <p className="text-sm text-muted">
                These count different things, so each is drawn against its own usual day. Point at a
                day for the real numbers, or see them apart.
              </p>
            )}
            {channels.length > 0 && <EveryDay channels={channels.map((c) => c.series)} />}
          </section>
          <ProjectTiles className="frame p-6" />
        </div>

        <section aria-label="Every number" className="frame flex min-w-0 flex-col gap-3 p-5 sm:p-6">
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-lg font-semibold">Readings</h2>
            <Select label="Sort" value={order} options={ORDERS} onChange={setOrder} />
          </div>
          <ul className="flex flex-col">
            {sorted(inArea, order).map((s, i, all) => {
              const key = keyOf(s)
              const slot = shown[key]
              const heads = order === 'area' && area === EVERYTHING && s.area !== all[i - 1]?.area
              return (
                <li key={key}>
                  {heads && (
                    <h3 className={`pb-1 text-xs text-muted ${i ? 'pt-4' : ''}`}>
                      {AREAS[s.area] ?? s.area}
                    </h3>
                  )}
                  <Reading
                    series={s}
                    days={days}
                    color={slot === undefined ? null : color(slot)}
                    onToggle={() => setPicked(toggled(shown, key))}
                  />
                </li>
              )
            })}
          </ul>
        </section>
      </div>
    </div>
  )
}

/** One number with its course in small. Pressed, it goes on the chart or comes off. */
function Reading({
  series,
  days,
  color,
  onToggle,
}: {
  series: StatSeries
  days: number
  /** Its colour on the chart; null when it isn't on it. */
  color: string | null
  onToggle: () => void
}) {
  const moved = change(series)
  const rounded = moved === null ? null : Math.round(moved)
  return (
    <button
      type="button"
      aria-pressed={color !== null}
      onClick={onToggle}
      className={`grid min-h-14 w-full grid-cols-[auto_minmax(0,1fr)_4.5rem_auto] items-center gap-3 rounded-xl px-3 py-1.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-arc ${
        color ? 'bg-arc/10' : 'hover:bg-arc/5'
      }`}
    >
      <Swatch color={color ?? ''} on={color !== null} />
      <span className="min-w-0">
        <span className="block truncate text-sm">{series.label}</span>
        <span className="block text-xs text-muted">{HOW[series.how]}</span>
      </span>
      <Course series={series} color={color ?? 'var(--color-muted)'} />
      <span className="min-w-20 text-right">
        <span className="block font-semibold tabular-nums">
          {amount(series.value, series.unit)}
        </span>
        <span className="block text-xs text-muted tabular-nums">
          {rounded === null ? (
            'nothing before'
          ) : rounded === 0 ? (
            'the same'
          ) : (
            <>
              <span className="sr-only">{rounded > 0 ? 'up ' : 'down '}</span>
              <span aria-hidden>{rounded > 0 ? '▲ ' : '▼ '}</span>
              {Math.abs(rounded)}%<span className="sr-only"> against the {days} days before</span>
            </>
          )}
        </span>
      </span>
    </button>
  )
}

function Course({ series, color }: { series: StatSeries; color: string }) {
  const at = series.points.flatMap((p, i) => (p.value === null ? [] : [{ i, value: p.value }]))
  const low = Math.min(...at.map((p) => p.value))
  const tall = Math.max(...at.map((p) => p.value)) - low
  const width = Math.max(1, series.points.length - 1)
  return (
    <svg viewBox="0 0 100 28" preserveAspectRatio="none" aria-hidden className="h-7 w-full">
      <polyline
        points={at
          .map((p) => `${(p.i / width) * 100},${tall ? 25 - ((p.value - low) / tall) * 22 : 14}`)
          .join(' ')}
        fill="none"
        strokeWidth="1.5"
        strokeLinejoin="round"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
        style={{ stroke: color }}
      />
    </svg>
  )
}

function EveryDay({ channels }: { channels: StatSeries[] }) {
  return (
    <details className="text-sm text-muted">
      <summary className="flex min-h-11 w-fit cursor-pointer items-center font-semibold hover:text-text focus-visible:outline-2 focus-visible:outline-arc">
        As a table
      </summary>
      <div className="max-h-80 overflow-auto">
        <table className="w-full tabular-nums">
          <thead className="sticky top-0 bg-panel">
            <tr>
              <th scope="col" className="py-2 pr-4 text-left font-normal">
                Day
              </th>
              {channels.map((s) => (
                <th key={keyOf(s)} scope="col" className="py-2 pr-4 text-right font-normal">
                  {s.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {channels[0].points
              .map((p, i) => (
                <tr key={p.day} className="border-t border-line">
                  <th scope="row" className="py-1.5 pr-4 text-left font-normal whitespace-nowrap">
                    {formatDay(p.day, { weekday: 'short', day: 'numeric', month: 'short' })}
                  </th>
                  {channels.map((s) => {
                    const value = s.points[i]?.value ?? null
                    return (
                      <td key={keyOf(s)} className="py-1.5 pr-4 text-right text-text">
                        {value === null ? 'No data' : amount(value, s.unit)}
                      </td>
                    )
                  })}
                </tr>
              ))
              .reverse()}
          </tbody>
        </table>
      </div>
    </details>
  )
}
