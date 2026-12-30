'use client'

import { useState, type KeyboardEvent, type PointerEvent } from 'react'

import type { StatSeries } from '@/lib/api-client'
import { formatDay } from '@/lib/dates'

const fine = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 })
const whole = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 })
const DENSE = 45 // days; past this a gap between bars is as wide as the bar and shimmers
const HOW = { average: 'a day on average', total: 'in all', latest: 'latest' } as const

export const amount = (value: number, unit: string | null) =>
  `${(Math.abs(value) < 1000 ? fine : whole).format(value)}${unit ? ` ${unit}` : ''}`

/** One measure: its headline number, a chart to scrub through (touch, mouse or arrow keys), and a table. */
export function StatChart({ series, days }: { series: StatSeries; days: number }) {
  const { points, unit, how, label } = series
  const [picked, setPicked] = useState<number | null>(null)
  const known = points.flatMap((p) => (p.value === null ? [] : [p.value]))
  const line = how === 'latest'
  const high = Math.max(...known)
  // Bars always start at zero. A line shows change, so it zooms to its own range.
  const pad = line ? (high - Math.min(...known) || Math.abs(high) * 0.02 || 1) * 0.15 : 0
  const top = high + pad || 1
  const bottom = line ? Math.min(...known) - pad : 0
  const height = (value: number) => ((value - bottom) / (top - bottom)) * 100

  function scrub(e: PointerEvent<HTMLDivElement>) {
    const box = e.currentTarget.getBoundingClientRect()
    const at = Math.floor(((e.clientX - box.left) / box.width) * points.length)
    setPicked(Math.min(Math.max(at, 0), points.length - 1))
  }

  function step(e: KeyboardEvent) {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key]
    if (!move) return
    e.preventDefault()
    setPicked((p) => Math.min(Math.max((p ?? points.length - 1) + move, 0), points.length - 1))
  }

  const point = picked === null ? null : points[picked]
  const day = (d: string) => formatDay(d, { weekday: 'short', day: 'numeric', month: 'short' })
  return (
    <article className="flex min-w-0 flex-col gap-3" aria-label={label}>
      <div>
        <h3 className="text-sm text-muted">{label}</h3>
        <p className="text-3xl font-semibold tracking-tight">{amount(series.value, unit)}</p>
        <p className="min-h-5 text-sm text-muted" aria-live="polite">
          {point ? (
            <>
              <span className="font-semibold text-text">
                {point.value === null ? 'No data' : amount(point.value, unit)}
              </span>{' '}
              {day(point.day)}
            </>
          ) : (
            <>
              {HOW[how]}
              {series.previous !== null &&
                `, ${amount(series.previous, unit)} the ${days} days before`}
            </>
          )}
        </p>
      </div>
      <div
        role="group"
        tabIndex={0}
        aria-label={`${label}, last ${days} days. Use the arrow keys to read each day.`}
        onPointerMove={scrub}
        onPointerDown={scrub}
        onPointerLeave={() => setPicked(null)}
        onBlur={() => setPicked(null)}
        onKeyDown={step}
        className="relative flex h-24 cursor-crosshair touch-pan-y items-end border-b border-line focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-arc"
      >
        {picked !== null && (
          <span
            aria-hidden
            className="absolute inset-y-0 w-px bg-muted/60"
            style={{ left: `${((picked + 0.5) / points.length) * 100}%` }}
          />
        )}
        {line ? (
          <Line points={points.map((p) => (p.value === null ? null : height(p.value)))} />
        ) : (
          points.map((p, i) => (
            <span
              key={p.day}
              aria-hidden
              className={`flex h-full flex-1 items-end justify-center ${points.length > DENSE ? '' : 'px-px'}`}
            >
              {p.value !== null && p.value > 0 && (
                <span
                  className={`w-full max-w-6 transition-colors ${points.length > DENSE ? '' : 'rounded-t-[4px]'} ${
                    picked === i ? 'bg-glint' : 'bg-arc/75'
                  }`}
                  style={{ height: `${Math.max(height(p.value), 2)}%` }}
                />
              )}
            </span>
          ))
        )}
      </div>
      <div className="flex justify-between text-xs text-muted" aria-hidden>
        <span>{formatDay(points[0].day, { day: 'numeric', month: 'short' })}</span>
        <span>Most: {amount(high, unit)}</span>
        <span>Today</span>
      </div>
      <details className="text-sm text-muted">
        <summary className="flex min-h-11 w-fit cursor-pointer items-center hover:text-text focus-visible:outline-2 focus-visible:outline-arc">
          See every day
        </summary>
        <div className="max-h-64 overflow-y-auto">
          <table className="w-full tabular-nums">
            <caption className="sr-only">{label} by day</caption>
            <tbody>
              {points.toReversed().map((p) => (
                <tr key={p.day} className="border-t border-line">
                  <th scope="row" className="py-1.5 text-left font-normal">
                    {day(p.day)}
                  </th>
                  <td className="py-1.5 pr-2 text-right text-text">
                    {p.value === null ? 'No data' : amount(p.value, unit)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </article>
  )
}

/** Readings joined across days without one; the last reading gets the dot. */
function Line({ points }: { points: (number | null)[] }) {
  const at = points.flatMap((y, i) =>
    y === null ? [] : [{ x: ((i + 0.5) / points.length) * 100, y }],
  )
  const last = at[at.length - 1]
  return (
    <>
      <svg
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        aria-hidden
        className="absolute inset-0 size-full"
      >
        <polyline
          points={at.map((p) => `${p.x},${100 - p.y}`).join(' ')}
          fill="none"
          strokeWidth="2"
          strokeLinejoin="round"
          strokeLinecap="round"
          vectorEffect="non-scaling-stroke"
          className="stroke-arc"
        />
      </svg>
      <span
        aria-hidden
        className="absolute size-2.5 -translate-x-1/2 translate-y-1/2 rounded-full bg-arc ring-2 ring-ink"
        style={{ left: `${last.x}%`, bottom: `${last.y}%` }}
      />
    </>
  )
}
