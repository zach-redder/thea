'use client'

import type { AgendaItem, Reminder } from '@/lib/api-client'
import { useNow } from '@/lib/use-now'

const SIZE = 320
const C = SIZE / 2
const DAY = 24 * 60

/** Minutes since midnight, kept inside the day being shown. */
function minutes(iso: string, date: Date): number {
  const start = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
  return Math.min(DAY, Math.max(0, (Date.parse(iso) - start) / 60_000))
}

/** Midnight at the bottom, noon at the top: the sun's own dial. */
function point(minute: number, radius: number): [number, number] {
  const angle = (minute / DAY) * Math.PI * 2 + Math.PI / 2
  return [C + Math.cos(angle) * radius, C + Math.sin(angle) * radius]
}

function arc(from: number, to: number, radius: number): string {
  const [x1, y1] = point(from, radius)
  const [x2, y2] = point(Math.min(to, from + DAY - 1), radius)
  return `M${x1} ${y1}A${radius} ${radius} 0 ${to - from > DAY / 2 ? 1 : 0} 1 ${x2} ${y2}`
}

/** The whole day on one ring: what's on, reminders, and where you are in it. */
export function DayDial({ items, reminders }: { items: AgendaItem[]; reminders: Reminder[] }) {
  const now = useNow()
  const at = now && now.getHours() * 60 + now.getMinutes() + now.getSeconds() / 60
  return (
    <div className="relative mx-auto aspect-square w-full max-w-sm">
      {/* The agenda beside it says the same thing in words. */}
      <svg viewBox={`0 0 ${SIZE} ${SIZE}`} className="size-full" aria-hidden>
        {Array.from({ length: 96 }, (_, i) => {
          const minute = i * 15
          const hour = i % 4 === 0
          const [x1, y1] = point(minute, 150)
          const [x2, y2] = point(minute, hour ? 141 : 146)
          const gone = at !== null && minute <= at
          return (
            <line
              key={i}
              {...{ x1, y1, x2, y2 }}
              strokeWidth={hour ? 2 : 1}
              className={gone ? 'stroke-arc' : 'stroke-line'}
            />
          )
        })}
        {[0, 6, 12, 18].map((h) => {
          const [x, y] = point(h * 60, 94)
          return (
            <text
              key={h}
              x={x}
              y={y}
              textAnchor="middle"
              dominantBaseline="central"
              className="fill-muted text-[12px] tabular-nums"
            >
              {String(h).padStart(2, '0')}
            </text>
          )
        })}
        <circle cx={C} cy={C} r="122" fill="none" strokeWidth="14" className="stroke-line/50" />
        {now &&
          items
            .filter((i) => !i.allDay)
            .map((i, n) => {
              const from = minutes(i.start, now)
              const to = Math.max(from + 8, minutes(i.end, now))
              const past = Date.parse(i.end) <= now.getTime()
              const running = !past && Date.parse(i.start) <= now.getTime()
              return (
                <path
                  key={n}
                  d={arc(from, to, 122)}
                  fill="none"
                  strokeWidth="14"
                  className={
                    running
                      ? 'stroke-glint drop-shadow-[0_0_8px_var(--color-arc)]'
                      : past
                        ? 'stroke-muted/50'
                        : 'stroke-arc'
                  }
                />
              )
            })}
        {now &&
          reminders.map((r) => {
            const [cx, cy] = point(minutes(r.dueAt, now), 108)
            return <circle key={r.id} {...{ cx, cy }} r="4" className="fill-glint" />
          })}
        {at !== null && (
          <g>
            <line
              x1={point(at, 108)[0]}
              y1={point(at, 108)[1]}
              x2={point(at, 154)[0]}
              y2={point(at, 154)[1]}
              strokeWidth="3"
              strokeLinecap="round"
              className="stroke-text drop-shadow-[0_0_6px_var(--color-glint)]"
            />
          </g>
        )}
      </svg>
      <p className="absolute inset-0 grid place-content-center text-center">
        <span className="text-4xl font-light tabular-nums">
          {now &&
            new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' }).format(now)}
        </span>
      </p>
    </div>
  )
}
