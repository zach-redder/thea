'use client'

import { useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react'

import type { StatSeries } from '@/lib/api-client'
import { formatDay } from '@/lib/dates'
import { keyOf, scaleFor, ticks, type Scale } from '@/lib/stats'

export type Channel = { series: StatSeries; color: string }
export type Style = 'line' | 'bar'

const fine = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 })
const whole = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 })
const short = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 })
const LEFT_OF = 0.6 // past this the readout stands on the other side of the line

export const amount = (value: number, unit: string | null) =>
  `${(Math.abs(value) < 1000 ? fine : whole).format(value)}${unit ? ` ${unit}` : ''}`

/** Everything picked, over the same days: in one chart, or each in a lane of its own. One line reads them all. */
export function StatScope({
  channels,
  style,
  lanes,
  weeks,
}: {
  channels: Channel[]
  style: Style
  lanes: boolean
  /** Each point is a week. */
  weeks: boolean
}) {
  const [picked, setPicked] = useState<number | null>(null)
  const points = channels[0].series.points
  const last = points.length - 1
  const at = picked === null ? null : Math.min(picked, last)

  function scrub(e: PointerEvent<HTMLDivElement>) {
    const box = e.currentTarget.getBoundingClientRect()
    const to = Math.floor(((e.clientX - box.left) / box.width) * points.length)
    setPicked(Math.min(Math.max(to, 0), last))
  }
  function step(e: KeyboardEvent) {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key]
    if (!by) return
    e.preventDefault()
    setPicked((p) => Math.min(Math.max((p ?? last) + by, 0), last))
  }

  const plots = lanes ? channels.map((c) => [c]) : [channels]
  const x = at === null ? 0 : (at + 0.5) / points.length
  const names = channels.map((c) => c.series.label).join(', ')
  return (
    <div className="flex flex-col gap-2 pl-11">
      <div
        role="group"
        tabIndex={0}
        aria-label={`${names}. Use the arrow keys to read each ${weeks ? 'week' : 'day'}.`}
        onPointerMove={scrub}
        onPointerDown={scrub}
        onPointerLeave={() => setPicked(null)}
        onBlur={() => setPicked(null)}
        onKeyDown={step}
        className="relative flex cursor-crosshair touch-pan-y flex-col gap-4 focus-visible:outline-2 focus-visible:outline-offset-8 focus-visible:outline-arc"
      >
        {plots.map((plot) => (
          <Plot
            key={plot.map((c) => keyOf(c.series)).join()}
            channels={plot}
            style={style}
            at={at}
            className={lanes ? 'h-28' : 'h-72 xl:h-96'}
          />
        ))}
        {at !== null && (
          <>
            <span
              aria-hidden
              className="pointer-events-none absolute inset-y-0 w-px bg-glint/70 shadow-[0_0_10px_var(--color-arc)]"
              style={{ left: `${x * 100}%` }}
            />
            <div
              role="status"
              className="pointer-events-none absolute top-2 z-10 flex min-w-44 flex-col gap-1.5 rounded-xl border border-arc/50 bg-ink/90 px-3.5 py-2.5 text-sm shadow-[0_0_24px_-8px_var(--color-arc)] backdrop-blur"
              style={
                x > LEFT_OF
                  ? { right: `calc(${(1 - x) * 100}% + 12px)` }
                  : { left: `calc(${x * 100}% + 12px)` }
              }
            >
              <p className="text-xs text-muted">
                {weeks && 'A day in the week of '}
                {formatDay(points[at].day, { weekday: 'short', day: 'numeric', month: 'short' })}
              </p>
              {channels.map(({ series, color }) => {
                const value = series.points[at]?.value ?? null
                return (
                  <p key={keyOf(series)} className="flex items-center gap-2 whitespace-nowrap">
                    <Swatch color={color} />
                    <span className="text-muted">{series.label}</span>
                    <span className="ml-auto pl-4 font-semibold tabular-nums">
                      {value === null ? 'No data' : amount(value, series.unit)}
                    </span>
                  </p>
                )
              })}
            </div>
          </>
        )}
      </div>
      <div className="flex justify-between text-xs text-muted" aria-hidden>
        <span>{formatDay(points[0].day, { day: 'numeric', month: 'short' })}</span>
        {points.length > 4 && (
          <span>
            {formatDay(points[Math.floor(last / 2)].day, { day: 'numeric', month: 'short' })}
          </span>
        )}
        <span>{weeks ? 'This week' : 'Today'}</span>
      </div>
    </div>
  )
}

export function Swatch({ color, on = true }: { color: string; on?: boolean }) {
  return (
    <span
      aria-hidden
      className={`size-2.5 shrink-0 rounded-[3px] border transition-colors duration-200 ${on ? '' : 'border-muted/60'}`}
      style={on ? { background: color, borderColor: color, boxShadow: `0 0 8px ${color}` } : {}}
    />
  )
}

function Plot({
  channels,
  style,
  at,
  className,
}: {
  channels: Channel[]
  style: Style
  at: number | null
  className: string
}) {
  const scale = scaleFor(
    channels.map((c) => c.series),
    style,
  )
  const height = (value: number) => ((value - scale.bottom) / (scale.top - scale.bottom)) * 100
  return (
    <div className={`relative ${className}`}>
      {ticks(scale.bottom, scale.top).map((t) => {
        const usual = scale.kind === 'usual' && t === 100
        return (
          <span
            key={t}
            aria-hidden
            className={`absolute inset-x-0 h-px ${usual ? 'bg-arc/45' : 'bg-line/70'}`}
            style={{ bottom: `${height(t)}%` }}
          >
            <span
              className={`absolute -top-2 right-full pr-2 text-xs whitespace-nowrap tabular-nums ${usual ? 'text-glint' : 'text-muted'}`}
            >
              {usual ? 'usual' : scale.kind === 'usual' ? `${t}%` : short.format(t)}
            </span>
          </span>
        )
      })}
      <div key={style} className="sweep absolute inset-0">
        {style === 'line' ? (
          <Lines channels={channels} scale={scale} height={height} />
        ) : (
          <Bars channels={channels} scale={scale} height={height} at={at} />
        )}
      </div>
      {style === 'line' &&
        at !== null &&
        channels.map(({ series, color }) => {
          const value = series.points[at]?.value ?? null
          if (value === null) return null
          return (
            <Dot
              key={keyOf(series)}
              color={color}
              x={((at + 0.5) / series.points.length) * 100}
              y={height(scale.at(series, value))}
            />
          )
        })}
      {channels.length === 1 && (
        <p className="pointer-events-none absolute -top-1 left-2 rounded bg-ink/60 px-1.5 text-xs text-muted">
          {channels[0].series.label}
          {channels[0].series.unit && `, ${channels[0].series.unit}`}
        </p>
      )}
    </div>
  )
}

function Dot({ color, x, y }: { color: string; x: number; y: number }) {
  return (
    <span
      aria-hidden
      className="absolute size-2.5 -translate-x-1/2 translate-y-1/2 rounded-full ring-2 ring-ink"
      style={{ background: color, left: `${x}%`, bottom: `${y}%` }}
    />
  )
}

type Drawn = { channels: Channel[]; scale: Scale; height: (value: number) => number }

/** Joined across days without a reading; the last one gets the dot. */
function Lines({ channels, scale, height }: Drawn) {
  const drawn = channels.map(({ series, color }) => ({
    key: keyOf(series),
    color,
    points: series.points.flatMap((p, i) =>
      p.value === null
        ? []
        : [{ x: ((i + 0.5) / series.points.length) * 100, y: height(scale.at(series, p.value)) }],
    ),
  }))
  return (
    <>
      <svg
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        aria-hidden
        className="absolute inset-0 size-full overflow-visible"
      >
        {drawn.map(({ key, color, points }) => (
          <g
            key={key}
            fill="none"
            strokeLinejoin="round"
            strokeLinecap="round"
            style={{ stroke: color }}
          >
            {/* The glow is a wider line: a blur would be stretched along with the picture. */}
            {[7, 2].map((thick) => (
              <polyline
                key={thick}
                points={points.map((p) => `${p.x},${100 - p.y}`).join(' ')}
                strokeWidth={thick}
                strokeOpacity={thick > 2 ? 0.16 : 1}
                vectorEffect="non-scaling-stroke"
              />
            ))}
          </g>
        ))}
      </svg>
      {drawn.map(({ key, color, points }) => {
        const end = points.at(-1)
        return end && <Dot key={key} color={color} x={end.x} y={end.y} />
      })}
    </>
  )
}

/** Side by side for each day, from zero. */
function Bars({ channels, scale, height, at }: Drawn & { at: number | null }) {
  return (
    <div aria-hidden className="absolute inset-0 flex">
      {channels[0].series.points.map((p, i) => (
        <span
          key={p.day}
          className={`flex h-full min-w-0 flex-1 items-end justify-center gap-[2px] transition-opacity ${
            at !== null && at !== i ? 'opacity-45' : ''
          }`}
          // Of the whole chart's width, so a tenth of the day's own share on either side.
          style={{ paddingInline: `${10 / channels[0].series.points.length}%` }}
        >
          {channels.map(({ series, color }) => {
            const value = series.points[i]?.value ?? null
            return (
              <span
                key={keyOf(series)}
                className="max-w-7 min-w-px flex-1 rounded-t-[4px]"
                style={
                  {
                    height: value ? `${Math.max(height(scale.at(series, value)), 0.7)}%` : 0,
                    background: color,
                  } as CSSProperties
                }
              />
            )
          })}
        </span>
      ))}
    </div>
  )
}
