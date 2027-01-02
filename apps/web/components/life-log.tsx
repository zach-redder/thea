'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'

import { Columns } from '@/components/columns'
import { Icon, type IconName } from '@/components/icons'
import { LoadGate } from '@/components/load-gate'
import { theaApi, type LifeDay, type LifeMoment, type LifeNumber } from '@/lib/api-client'
import { formatDay, formatTime } from '@/lib/dates'
import { onClock, parts, span } from '@/lib/life'
import { errorText, useLoaded } from '@/lib/use-loaded'

const PAGE_DAYS = 21
const SEARCH_DEBOUNCE_MS = 250

const ICONS: Record<string, IconName> = {
  happened: 'life',
  task: 'tasks',
  focus: 'focus',
  habit: 'habits',
  talk: 'talk',
}

const FROM: Record<string, string> = {
  github: 'GitHub',
  calendar: 'Calendar',
  phone: 'Saved from your phone',
}

const NUMBER: Record<string, (n: LifeNumber) => [string, string]> = {
  hours: (n) => [span(Math.round(n.value * 60)), 'asleep'],
  steps: (n) => [n.value.toLocaleString(), 'steps'],
  exercise_minutes: (n) => [span(n.value), 'of exercise'],
  running_miles: (n) => [`${Number(n.value.toFixed(1))} mi`, 'run'],
}

const DOT: Record<string, string> = {
  task: 'bg-glint shadow-[0_0_8px_var(--color-arc)]',
  talk: 'border border-arc bg-ink',
}

function months(days: LifeDay[]): { month: string; days: LifeDay[] }[] {
  const groups: { month: string; days: LifeDay[] }[] = []
  for (const day of days) {
    const month = formatDay(day.day, { month: 'long', year: 'numeric' })
    const last = groups.at(-1)
    if (last?.month === month) last.days.push(day)
    else groups.push({ month, days: [day] })
  }
  return groups
}

/** The diary: what Zach did, a day at a time. What she knows about Zach is on the Memory page. */
export function LifeLog() {
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [moreError, setMoreError] = useState('')
  const { data, setData, state, error, busy, reload } = useLoaded(
    () => theaApi.lifeLog({ search: search || undefined, limit: PAGE_DAYS }),
    search,
  )

  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(query.trim()), SEARCH_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [query])

  async function older(from: NonNullable<typeof data>) {
    setMoreError('')
    try {
      const page = await theaApi.lifeLog({
        search: search || undefined,
        offset: from.items.length,
        limit: PAGE_DAYS,
      })
      // If a search or refresh replaced the list meanwhile, this page belongs to the old one.
      setData((prev) => (prev === from ? { ...page, items: [...from.items, ...page.items] } : prev))
    } catch (err) {
      setMoreError(errorText(err))
    }
  }

  return (
    <section className="flex flex-col gap-6 pt-6">
      <header className="flex flex-col gap-2 pr-14 lg:pr-0">
        <h1 className="text-3xl font-bold tracking-tight">Life log</h1>
        <p className="max-w-prose text-muted">
          Your days, written down by themselves: what you finished, focused on, kept up and talked
          about.
        </p>
      </header>
      <label>
        <span className="sr-only">Search your days</span>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="When did I…"
          maxLength={200}
          className="min-h-11 w-full rounded-full border border-line bg-panel/80 px-5 text-base placeholder:text-muted/80 focus:border-arc focus:outline-none"
        />
      </label>
      {state !== 'ready' && <LoadGate state={state} error={error} onRetry={reload} rows={5} />}
      {data && state === 'ready' && data.items.length === 0 && (
        <p className="max-w-prose text-muted">
          {search
            ? `No day mentions “${search}”.`
            : 'No days yet. Finish a task, keep a habit or talk to THEA, and today starts here.'}
        </p>
      )}
      {data && state !== 'unpaired' && data.items.length > 0 && (
        <div
          className={`flex flex-col gap-10 transition-opacity duration-200 ${busy ? 'opacity-50' : ''}`}
          aria-busy={busy}
        >
          {months(data.items).map((group) => (
            <section key={group.month} className="flex flex-col gap-4">
              <h2 className="text-xl font-semibold">{group.month}</h2>
              <ol className="flex flex-col gap-5">
                {group.days.map((day) => (
                  <Day key={day.day} day={day} />
                ))}
              </ol>
            </section>
          ))}
          {moreError && (
            <p role="alert" className="text-sm text-alert">
              {moreError}
            </p>
          )}
          {data.hasMore && (
            <button
              type="button"
              onClick={() => void older(data)}
              className="min-h-11 self-center rounded-full border border-line px-6 text-sm font-semibold transition-colors hover:border-arc focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc"
            >
              Show earlier days
            </button>
          )}
        </div>
      )}
    </section>
  )
}

function Day({ day }: { day: LifeDay }) {
  const made = parts(day.moments)
  return (
    <li className="frame grid gap-x-10 gap-y-5 p-6 lg:grid-cols-[13rem_minmax(0,1fr)]">
      <div className="flex flex-wrap items-center gap-x-8 gap-y-3 lg:flex-col lg:items-start">
        <h3 className="flex items-baseline gap-2.5">
          <span className="text-4xl leading-none font-light text-glint tabular-nums">
            {formatDay(day.day, { day: 'numeric' })}
          </span>
          <span className="text-muted">{formatDay(day.day, { weekday: 'long' })}</span>
        </h3>
        {day.numbers.length > 0 && (
          <ul className="flex flex-wrap gap-x-5 gap-y-1 text-sm lg:flex-col">
            {day.numbers.map((n) => {
              const [value, what] = NUMBER[n.name]?.(n) ?? [`${n.value}`, n.label]
              return (
                <li key={n.name} className="text-muted">
                  <span className="font-semibold text-text">{value}</span> {what}
                </li>
              )
            })}
          </ul>
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-5">
        <Clock moments={day.moments} />
        {made.length === 0 ? (
          <p className="text-muted">Nothing written down but the numbers.</p>
        ) : (
          <Columns
            most={2}
            items={made.map((part) => ({
              key: part.key,
              tall: 1 + (part.key === 'habit' ? 1 : part.moments.length),
              card: (
                <section className="flex min-w-0 gap-3">
                  <Icon name={ICONS[part.key]} className="mt-0.5 size-5 shrink-0 text-arc" />
                  <div className="flex min-w-0 flex-col gap-1">
                    <h4 className="text-sm text-muted">{part.title}</h4>
                    {part.key === 'habit' ? (
                      <p>{part.moments.map((m) => m.text).join(', ')}</p>
                    ) : (
                      <ul className="flex flex-col gap-1.5">
                        {part.moments.map((m, i) => (
                          <Line key={i} moment={m} />
                        ))}
                      </ul>
                    )}
                  </div>
                </section>
              ),
            }))}
          />
        )}
      </div>
    </li>
  )
}

function Line({ moment: m }: { moment: LifeMoment }) {
  const about =
    m.kind === 'focus' && m.minutes !== null && m.at
      ? `${span(m.minutes)} from ${formatTime(m.at)}`
      : FROM[m.kind]
  return (
    <li className="max-w-[68ch] leading-relaxed break-words">
      {m.text || 'A session'}
      {about && <span className="ml-2 text-xs text-muted">{about}</span>}
      {m.conversationId !== null && (
        <Link
          href={`/logs#session-${m.conversationId}`}
          className="ml-2 text-xs whitespace-nowrap text-muted underline-offset-4 hover:text-arc hover:underline focus-visible:outline-2 focus-visible:outline-arc"
        >
          Read it back
        </Link>
      )}
    </li>
  )
}

/** Midnight to midnight: sessions as bars, the rest as points. The list under it says the same in words. */
function Clock({ moments }: { moments: LifeMoment[] }) {
  const placed = onClock(moments)
  if (placed.length === 0) return null
  return (
    <div aria-hidden className="pt-1">
      <div className="relative h-3">
        <span className="absolute inset-x-0 top-1/2 h-px bg-line" />
        {[25, 50, 75].map((x) => (
          <span
            key={x}
            className="absolute top-1/2 h-2 w-px -translate-y-1/2 bg-line"
            style={{ left: `${x}%` }}
          />
        ))}
        {placed.map(({ moment, left, width }, i) =>
          moment.kind === 'focus' ? (
            <span
              key={i}
              title={moment.text}
              className="absolute top-1/2 h-1.5 min-w-1 -translate-y-1/2 rounded-full bg-arc shadow-[0_0_10px_var(--color-arc)]"
              style={{ left: `${left}%`, width: `${width}%` }}
            />
          ) : (
            <span
              key={i}
              title={moment.text}
              className={`absolute top-1/2 size-2 -translate-1/2 rounded-full ${DOT[moment.kind] ?? 'bg-arc'}`}
              style={{ left: `${left}%` }}
            />
          ),
        )}
      </div>
      <div className="relative mt-1 h-4 text-xs text-muted">
        {[6, 12, 18].map((hour) => (
          <span
            key={hour}
            className="absolute -translate-x-1/2"
            style={{ left: `${(hour / 24) * 100}%` }}
          >
            {new Intl.DateTimeFormat(undefined, { hour: 'numeric' }).format(
              new Date(2027, 0, 1, hour),
            )}
          </span>
        ))}
      </div>
    </div>
  )
}
