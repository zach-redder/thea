'use client'

import { useState } from 'react'

import { Icon } from '@/components/icons'
import { theaApi } from '@/lib/api-client'
import { formatDay, formatTime } from '@/lib/dates'
import type { Panel, Trend, WorkshopRow } from '@/lib/hologram'
import { play } from '@/lib/sound'
import { errorText } from '@/lib/use-loaded'
import { useTold } from '@/lib/use-told'

const number = (value: number) => value.toLocaleString(undefined, { maximumFractionDigits: 1 })

const when = (at: string) =>
  at.length === 10
    ? formatDay(at, { day: 'numeric', month: 'short' })
    : `${new Date(at).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })}, ${formatTime(at)}`

/** One of the workshop's panels. `onPull`: a line is taken out, to stand on its own. */
export function WorkshopPanel({
  panel,
  onPull,
}: {
  panel: Panel
  onPull: (title: string, text: string) => void
}) {
  const [failed, setFailed] = useState('')
  const told = useTold(panel.rows.map((r) => r.label))
  const attempt = (work: Promise<unknown>) => {
    setFailed('')
    play('tick')
    work.catch((err: unknown) => setFailed(errorText(err)))
  }
  const press = (row: WorkshopRow) => {
    if (row.topic) attempt(theaApi.openWorkshop(row.topic))
    else if (row.opens) attempt(theaApi.launch(row.opens))
    else onPull(panel.title, [row.label, row.value].filter(Boolean).join('\n'))
  }
  return (
    <section className="w-84">
      <h2 className="mb-3 text-sm font-medium text-glint">{panel.title}</h2>
      {panel.trend && <TrendLine trend={panel.trend} />}
      {panel.look === 'facts' && (
        <dl className="flex flex-col gap-2">
          {panel.rows.map((r, i) => (
            <div key={r.label} data-told={told(i)} className="flex justify-between gap-5">
              <dt className="shrink-0 text-sm text-muted">{r.label}</dt>
              <dd className="line-clamp-4 text-right leading-snug font-medium">{r.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {(panel.look === 'list' || panel.look === 'tiles') && (
        <ul className={panel.look === 'tiles' ? 'flex flex-wrap gap-2' : 'flex flex-col gap-0.5'}>
          {panel.rows.map((r, i) => (
            <li key={i} data-told={told(i)} className={panel.look === 'tiles' ? 'max-w-full' : ''}>
              <button
                type="button"
                onClick={() => press(r)}
                className={
                  panel.look === 'tiles'
                    ? 'max-w-full rounded-2xl border border-arc/50 bg-arc/10 px-3.5 py-2 text-left transition-colors hover:border-glint hover:bg-arc/25 focus-visible:outline-2 focus-visible:outline-arc'
                    : '-mx-2 flex w-[calc(100%+1rem)] items-start gap-2 rounded-xl px-2 py-1.5 text-left transition-colors hover:bg-arc/15 focus-visible:outline-2 focus-visible:outline-arc'
                }
              >
                <span className="min-w-0 flex-1">
                  <span className="line-clamp-2 leading-snug font-medium">{r.label}</span>
                  {(r.value || r.at) && (
                    <span className="line-clamp-1 text-sm break-all text-muted">
                      {[r.at && when(r.at), r.value].filter(Boolean).join(', ')}
                    </span>
                  )}
                </span>
                {r.opens && <Icon name="open" className="mt-1 size-4 shrink-0 text-arc" />}
              </button>
            </li>
          ))}
        </ul>
      )}
      {failed && (
        <p role="alert" className="mt-2 text-sm text-alert">
          {failed}
        </p>
      )}
    </section>
  )
}

const W = 336
const H = 96
const HOW = { average: 'a day', total: 'in total', latest: 'last time' }

/** A month of one number. A day without one is a gap, not a zero. */
function TrendLine({ trend }: { trend: Trend }) {
  const [on, setOn] = useState<number | null>(null)
  const { points } = trend
  const known = points.filter((p): p is number => p !== null)
  const [low, high] = [Math.min(...known), Math.max(...known)]
  const x = (i: number) => (i / Math.max(1, points.length - 1)) * W
  const y = (v: number) => H - 8 - ((v - low) / (high - low || 1)) * (H - 20)
  const line = points
    .map((p, i) => (p === null ? '' : `${points[i - 1] == null ? 'M' : 'L'}${x(i)} ${y(p)}`))
    .join('')
  const day = (i: number) => {
    const date = new Date(`${trend.since}T12:00`)
    date.setDate(date.getDate() + i)
    return date.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
  }
  const last = points.findLastIndex((p) => p !== null)
  const mark = on ?? last
  const more = trend.previous === null ? null : trend.value - trend.previous
  const unit = trend.unit ? ` ${trend.unit}` : ''
  return (
    <>
      <p className="flex items-baseline gap-2">
        <span className="glow text-4xl font-extralight tracking-tight tabular-nums">
          {number(on === null ? trend.value : (points[on] ?? 0))}
          <span className="text-lg">{unit}</span>
        </span>
        <span className="text-sm text-muted">{on === null ? HOW[trend.how] : day(on)}</span>
      </p>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`${points.length} days, from ${number(low)} to ${number(high)}${unit}`}
        className="mt-2 w-full overflow-visible"
        onPointerLeave={() => setOn(null)}
        onPointerMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect()
          const at = ((e.clientX - box.left) / box.width) * (points.length - 1)
          const near = points
            .flatMap((p, i) => (p === null ? [] : [i]))
            .reduce((a, b) => (Math.abs(b - at) < Math.abs(a - at) ? b : a), last)
          setOn(near)
        }}
      >
        <rect width={W} height={H} fill="transparent" />
        <path d={`M0 ${H - 1}H${W}`} className="stroke-line" />
        <path d={line} pathLength={1} fill="none" strokeWidth="2" className="draw stroke-arc" />
        {points.map(
          (p, i) =>
            p !== null &&
            points[i - 1] == null &&
            points[i + 1] == null && (
              <circle key={i} cx={x(i)} cy={y(p)} r="2.5" className="fill-arc" />
            ),
        )}
        {mark >= 0 && points[mark] !== null && (
          <>
            {on !== null && (
              <path d={`M${x(mark)} 0V${H}`} strokeDasharray="2 4" className="stroke-glint/70" />
            )}
            <circle cx={x(mark)} cy={y(points[mark])} r="4.5" className="fill-glint" />
          </>
        )}
      </svg>
      {more !== null && (
        <p className="mt-1 text-sm text-muted tabular-nums">
          {Math.abs(more) < 0.05
            ? 'Same as the month before'
            : `${number(Math.abs(more))}${unit} ${more > 0 ? 'more' : 'less'} than the month before`}
        </p>
      )}
    </>
  )
}
