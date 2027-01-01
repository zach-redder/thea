'use client'

import { useEffect, useState } from 'react'

import { DayDial } from '@/components/day-dial'
import { HabitRing } from '@/components/habit-ring'
import { FocusHow, type How } from '@/components/focus-how'
import { FocusNow } from '@/components/focus-now'
import { TaskRow } from '@/components/task-row'
import { ComputerModel, Model } from '@/components/hologram/model'
import { Icon } from '@/components/icons'
import { JobCard } from '@/components/job-card'
import { Protocols } from '@/components/protocols'
import { theaApi, type Focus as FocusState } from '@/lib/api-client'
import { formatDay, formatTime } from '@/lib/dates'
import type { Shape, View } from '@/lib/hologram'
import { play } from '@/lib/sound'
import { split } from '@/lib/tasks'
import { useHabitLog } from '@/lib/use-habit-log'
import { useTasks } from '@/lib/use-tasks'
import { useJobs } from '@/lib/use-jobs'
import { errorText, useLoaded } from '@/lib/use-loaded'
import { useNow } from '@/lib/use-now'
import { useTold } from '@/lib/use-told'

const PC_EVERY_MS = 2_500
const FAHRENHEIT = new Set(['US', 'BS', 'BZ', 'KY', 'LR', 'PW'])

/** Draws whatever she has up. `onDone`: it has been dealt with. */
export function Instrument({
  shape,
  scale,
  onDone,
}: {
  shape: Shape
  /** How big it's held right now. */
  scale: number
  onDone: () => void
}) {
  switch (shape.kind) {
    case 'weather':
      return <Weather {...shape} />
    case 'agenda':
      return <Agenda {...shape} />
    case 'music':
      return <Music {...shape} />
    case 'sheet':
      return <Sheet {...shape} />
    case 'instrument':
      if (shape.name === 'pc_model') return <ComputerModel scale={scale} />
      if (shape.name === 'tasks') return <Tasks />
      if (shape.name === 'focus') return <Focus />
      return shape.name === 'pc' ? <Pc /> : shape.name === 'day' ? <Day /> : <Habits />
    case 'model':
      return <Model title={shape.title} parts={shape.parts} scale={scale} />
    case 'protocols':
      return (
        <section className="flex w-72 flex-col gap-3">
          <h2 className="text-sm font-medium text-glint">Protocols</h2>
          <Protocols brief />
        </section>
      )
    case 'job':
      return <OneJob id={shape.id} />
    case 'workshop':
      return null // spread out by the page itself
    case 'words':
      return (
        <div className="max-w-sm min-w-48">
          {shape.title && <p className="mb-1 text-sm font-medium text-glint">{shape.title}</p>}
          <p className="glow text-lg leading-snug font-light text-pretty">{shape.text}</p>
        </div>
      )
    case 'alert':
      return <Alert {...shape} />
    case 'reminder':
      return <Reminder {...shape} onDone={onDone} />
    case 'offer':
      return <Offer {...shape} onDone={onDone} />
    case 'saved':
      return <Saved {...shape} />
  }
}

function OneJob({ id }: { id: string }) {
  const job = useJobs().find((j) => j.id === id)
  return <div className="w-88">{job && <JobCard job={job} />}</div>
}

function Heading({ children }: { children: React.ReactNode }) {
  return <h2 className="mb-3 text-sm font-medium text-glint">{children}</h2>
}

function Waiting({ failed }: { failed: string }) {
  return (
    <p className="w-56 text-sm text-muted" role="status">
      {failed || <span className="tool-scan">One moment</span>}
    </p>
  )
}

// --- weather

const inFahrenheit = () =>
  typeof navigator !== 'undefined' &&
  FAHRENHEIT.has(new Intl.Locale(navigator.language).region ?? '')
const degrees = (celsius: number) =>
  `${Math.round(inFahrenheit() ? (celsius * 9) / 5 + 32 : celsius)}°`
const wind = (kmh: number) =>
  inFahrenheit() ? `${Math.round(kmh / 1.609)} mph` : `${Math.round(kmh)} km/h`

const CLOUD = 'M7 17h10a3.5 3.5 0 0 0 .4-7A5.5 5.5 0 0 0 7 9.5 3.8 3.8 0 0 0 7 17z'

/** WMO weather codes, as a line drawing. */
function Sky({ code, className }: { code: number; className: string }) {
  const sun = code <= 1
  const wet = (code >= 51 && code <= 67) || (code >= 80 && code <= 82) || code >= 95
  const snow = (code >= 71 && code <= 77) || code === 85 || code === 86
  return (
    <svg
      viewBox="0 0 24 24"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      {sun ? (
        <>
          <circle cx="12" cy="12" r="4" />
          <path
            className="turn"
            d="M12 3.5v2M12 18.5v2M3.5 12h2M18.5 12h2M6 6l1.4 1.4M16.6 16.6 18 18M18 6l-1.4 1.4M7.4 16.6 6 18"
          />
        </>
      ) : (
        <g transform={wet || snow ? 'translate(0 -3)' : undefined}>
          <path d={CLOUD} />
          {code === 2 && <path d="M15.5 6a3 3 0 0 1 4 3.5" />}
          {code >= 45 && code <= 48 && <path d="M6 20h12M8 22.5h8" />}
          {wet && <path d="m9 19.5-1 3M13 19.5l-1 3M17 19.5l-1 3" />}
          {snow && <path strokeWidth="2" d="M8.5 20.5h.01M12 22.5h.01M15.5 20.5h.01" />}
        </g>
      )}
    </svg>
  )
}

const W = 336
const H = 74

function Weather({
  place,
  temperature,
  code,
  text,
  wind: blowing,
  hours,
  days,
}: View & { kind: 'weather' }) {
  const low = Math.min(...hours, temperature)
  const high = Math.max(...hours, temperature)
  const at = (t: number, i: number): [number, number] => [
    (i / Math.max(1, hours.length - 1)) * W,
    H - 8 - ((t - low) / Math.max(1, high - low)) * (H - 26),
  ]
  const points = hours.map(at)
  // A curve through every point, each leaving in the direction of its neighbours (Catmull-Rom).
  const line = points
    .map(([x, y], i) => {
      if (i === 0) return `M${x} ${y}`
      const [ax, ay] = points[i - 2] ?? points[i - 1]
      const [bx, by] = points[i - 1]
      const [cx, cy] = points[i + 1] ?? points[i]
      return `C${bx + (x - ax) / 6} ${by + (y - ay) / 6} ${x - (cx - bx) / 6} ${y - (cy - by) / 6} ${x} ${y}`
    })
    .join('')
  const peak = hours.indexOf(Math.max(...hours))
  return (
    <section className="w-84">
      <div className="flex items-center gap-4">
        <Sky code={code} className="glow size-18 shrink-0 text-glint" />
        <p className="glow text-7xl font-extralight tracking-tighter tabular-nums">
          {degrees(temperature)}
        </p>
        <p className="min-w-0 text-sm leading-snug">
          <span className="block truncate font-medium text-glint">{place}</span>
          <span className="block first-letter:uppercase">{text}</span>
          <span className="block text-muted">Wind {wind(blowing)}</span>
        </p>
      </div>
      {hours.length > 2 && (
        <svg viewBox={`0 0 ${W} ${H + 18}`} className="mt-3 w-full overflow-visible" aria-hidden>
          <defs>
            <linearGradient id="warmth" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="var(--color-arc)" stopOpacity=".35" />
              <stop offset="1" stopColor="var(--color-arc)" stopOpacity="0" />
            </linearGradient>
          </defs>
          <path d={`${line}V${H}H0Z`} fill="url(#warmth)" />
          <path d={line} pathLength={1} fill="none" strokeWidth="2" className="draw stroke-arc" />
          <circle cx={points[0][0]} cy={points[0][1]} r="4" className="fill-glint" />
          {peak > 2 && (
            <text
              x={points[peak][0]}
              y={points[peak][1] - 8}
              textAnchor={peak > hours.length - 3 ? 'end' : 'middle'}
              className="fill-text text-[12px] tabular-nums"
            >
              {degrees(hours[peak])}
            </text>
          )}
          {[0, 6, 12, 18].map(
            (h) =>
              h < hours.length && (
                <text key={h} x={at(low, h)[0]} y={H + 14} className="fill-muted text-[11px]">
                  {h === 0 ? 'now' : `+${h} h`}
                </text>
              ),
          )}
        </svg>
      )}
      {days.length > 1 && (
        <ul className="mt-3 flex justify-between gap-2 text-center text-xs">
          {days.slice(0, 6).map((d) => (
            <li key={d.day} className="flex-1">
              <span className="text-muted">{formatDay(d.day, { weekday: 'short' })}</span>
              <Sky code={d.code} className="mx-auto my-1 size-6 text-arc" />
              <span className="tabular-nums">{degrees(d.high)}</span>{' '}
              <span className="text-muted tabular-nums">{degrees(d.low)}</span>
              <span className="block text-glint tabular-nums">
                {d.rain !== null && d.rain >= 20 ? `${d.rain}%` : '\u00a0'}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

// --- the day

function Agenda({ events }: View & { kind: 'agenda' }) {
  const now = useNow(30_000)?.getTime() ?? 0
  const day = (iso: string) => (iso.length === 10 ? iso : new Date(iso).toLocaleDateString('en-CA'))
  const days = [...new Set(events.map((e) => day(e.start)))]
  const told = useTold(events.map((e) => e.title))
  return (
    <section className="w-76">
      {days.map((d) => (
        <div key={d} className="mb-4 last:mb-0">
          <Heading>{formatDay(d, { weekday: 'long', day: 'numeric', month: 'long' })}</Heading>
          <ol className="flex flex-col gap-3">
            {events
              .filter((e) => day(e.start) === d)
              .map((e, i) => {
                const from = Date.parse(e.start)
                const to = Date.parse(e.end)
                const running = !e.allDay && from <= now && now < to
                const gone = !e.allDay && to <= now
                return (
                  <li
                    key={i}
                    data-told={told(events.indexOf(e))}
                    className={`flex gap-3 ${gone ? 'opacity-50' : ''}`}
                  >
                    <span
                      aria-hidden
                      className={`relative w-0.5 shrink-0 rounded-full ${running ? 'bg-line' : 'bg-arc shadow-[0_0_10px_var(--color-arc)]'}`}
                    >
                      {running && (
                        <span
                          className="absolute inset-x-0 top-0 bg-glint shadow-[0_0_10px_var(--color-glint)]"
                          style={{ height: `${((now - from) / (to - from)) * 100}%` }}
                        />
                      )}
                    </span>
                    <span className="min-w-0">
                      <span className="block text-xs text-muted tabular-nums">
                        {e.allDay
                          ? 'All day'
                          : `${formatTime(e.start)} to ${formatTime(e.end)}${running ? ', on now' : ''}`}
                      </span>
                      <span className="block leading-snug font-medium">{e.title}</span>
                    </span>
                  </li>
                )
              })}
          </ol>
        </div>
      ))}
    </section>
  )
}

function Day() {
  const { data, error } = useLoaded(theaApi.today)
  const now = useNow(30_000)?.getTime() ?? 0
  if (!data) return <Waiting failed={error} />
  const next = data.agenda.items.find((i) => !i.allDay && Date.parse(i.end) > now)
  const minutes = next ? Math.round((Date.parse(next.start) - now) / 60_000) : 0
  const due = data.habits.filter((h) => h.due && h.today === null).length
  return (
    <section className="w-68">
      <DayDial items={data.agenda.items} reminders={data.reminders} />
      <div className="mt-3 text-center">
        <p className="glow leading-snug font-medium">{next ? next.title : 'Nothing else on'}</p>
        <p className="text-sm text-muted">
          {next &&
            (minutes <= 0
              ? `Until ${formatTime(next.end)}. `
              : minutes < 60
                ? `In ${minutes} min. `
                : `At ${formatTime(next.start)}. `)}
          {data.tasks.length > 0 &&
            `${data.tasks.length} ${data.tasks.length === 1 ? 'task' : 'tasks'} for today. `}
          {due > 0 && `${due} ${due === 1 ? 'habit' : 'habits'} to go.`}
        </p>
      </div>
    </section>
  )
}

function Tasks() {
  const { data, setData, error } = useLoaded(theaApi.tasks)
  const { settle, notice } = useTasks(setData)
  if (!data) return <Waiting failed={error} />
  const { today, later } = split(data)
  const shown = today.slice(0, 7)
  const more = today.length - shown.length
  const waiting = later.reduce((sum, g) => sum + g.tasks.length, 0)
  const all = today.length + data.done.length
  return (
    <section className="w-76">
      <Heading>
        {today.length ? `Today, ${data.done.length} of ${all} done` : 'Nothing left for today'}
      </Heading>
      <ul className="flex flex-col gap-1">
        {shown.map((t) => (
          <TaskRow key={t.id} task={t} today={data.today} onSettle={settle} />
        ))}
      </ul>
      {(more > 0 || waiting > 0) && (
        <p className="mt-2 text-sm text-muted">
          {more > 0 && `And ${more} more. `}
          {waiting > 0 && `${waiting} saved for later.`}
        </p>
      )}
      <p role="status" className="text-sm text-alert">
        {notice}
      </p>
    </section>
  )
}

function Focus() {
  const { data, setData, error } = useLoaded(theaApi.focus)
  if (!data) return <Waiting failed={error} />
  return (
    <section className="w-80">
      {data.session ? (
        <FocusNow session={data.session} onChange={setData} />
      ) : (
        <FocusStart onStart={setData} />
      )}
    </section>
  )
}

/** Pick a task for today and the session begins. */
function FocusStart({ onStart }: { onStart: (focus: FocusState) => void }) {
  const { data, error } = useLoaded(theaApi.tasks)
  const [how, setHow] = useState<How>({ minutes: null, hardcore: false })
  const [refused, setRefused] = useState('')
  if (!data) return <Waiting failed={error} />
  const { today, later } = split(data)
  const offered = (today.length ? today : later.flatMap((g) => g.tasks)).slice(0, 5)

  async function start(id: number) {
    setRefused('')
    try {
      onStart(await theaApi.startFocus([id], how.minutes, how.hardcore))
      play('triumph')
    } catch (err) {
      setRefused(errorText(err))
    }
  }

  if (!offered.length) return <Heading>Add a task first, then focus on it</Heading>
  return (
    <div className="flex flex-col gap-3 [&_[role=radio]]:px-2.5">
      <Heading>{how.hardcore ? 'Lock in on' : 'Focus on'}</Heading>
      <ul className="-mt-2 flex flex-col gap-1.5">
        {offered.map((t) => (
          <li key={t.id}>
            <button
              type="button"
              onClick={() => void start(t.id)}
              className="flex min-h-11 w-full items-center gap-3 rounded-xl border border-arc/30 px-3 py-1.5 text-left transition-colors hover:border-arc hover:bg-arc/15 focus-visible:outline-2 focus-visible:outline-arc"
            >
              <Icon name="focus" className="size-5 shrink-0 text-arc" />
              <span className="line-clamp-2 min-w-0">{t.title}</span>
            </button>
          </li>
        ))}
      </ul>
      <FocusHow how={how} onChange={setHow} />
      <p role="alert" className="text-sm text-alert empty:hidden">
        {refused}
      </p>
    </div>
  )
}

function Habits() {
  const { data, setData, error } = useLoaded(theaApi.habits)
  const { log, notice, celebrating } = useHabitLog((habit) =>
    setData((d) => d && { ...d, items: d.items.map((h) => (h.id === habit.id ? habit : h)) }),
  )
  if (!data) return <Waiting failed={error} />
  const due = data.items.filter((h) => h.due || h.today !== null).slice(0, 7)
  const done = due.filter((h) => h.today === 'done').length
  return (
    <section className="w-64">
      <Heading>{due.length ? `Habits, ${done} of ${due.length}` : 'No habits due today'}</Heading>
      <ul className="flex flex-col gap-1">
        {due.map((h) => (
          <li key={h.id} className="flex items-center gap-3">
            <HabitRing
              label={h.name}
              status={h.today}
              due={h.due}
              celebrate={celebrating === h.id}
              onToggle={() => void log(h, h.today === 'done' ? null : 'done')}
            />
            <span className="min-w-0 flex-1 truncate">{h.name}</span>
            {h.streak > 1 && <span className="text-sm text-glint tabular-nums">{h.streak}</span>}
          </li>
        ))}
      </ul>
      <p role="status" className="text-sm text-alert">
        {notice}
      </p>
    </section>
  )
}

// --- the computer

function Pc() {
  const { data, error, reload } = useLoaded(theaApi.machine)
  useEffect(() => {
    const timer = setInterval(reload, PC_EVERY_MS)
    return () => clearInterval(timer)
  }, [reload])
  if (!data) return <Waiting failed={error} />
  const gauges = [
    { name: 'Processor', full: data.cpu / 100, says: `${Math.round(data.cpu)}%` },
    {
      name: 'Memory',
      full: data.memoryUsed / data.memory,
      says: `${Math.round(data.memoryUsed)} of ${Math.round(data.memory)} GB`,
    },
    ...data.disks.slice(0, 3).map((d) => ({
      name: `Disk ${d.name}`,
      full: 1 - d.free / d.size,
      says: `${Math.round(d.free)} GB free`,
    })),
  ]
  return (
    <section className="flex w-84 items-center gap-6">
      <svg viewBox="0 0 160 160" className="size-36 shrink-0" aria-hidden>
        <circle
          cx="80"
          cy="80"
          r="77"
          fill="none"
          strokeWidth="2"
          strokeDasharray="1 7"
          className="turn stroke-arc"
        />
        {gauges.map((g, i) => {
          const r = 68 - i * 11
          return (
            <g key={g.name} transform="rotate(-90 80 80)" fill="none" strokeWidth="5">
              <circle cx="80" cy="80" r={r} className="stroke-line" />
              <circle
                cx="80"
                cy="80"
                r={r}
                pathLength={1}
                strokeDasharray={`${g.full} 1`}
                strokeLinecap="round"
                className={`transition-[stroke-dasharray] duration-700 ${g.full > 0.9 ? 'stroke-alert' : i === 0 ? 'stroke-glint' : 'stroke-arc'}`}
              />
            </g>
          )
        })}
      </svg>
      <dl className="flex min-w-0 flex-1 flex-col gap-1.5 text-sm">
        {gauges.map((g) => (
          <div key={g.name}>
            <dt className="text-xs text-muted">{g.name}</dt>
            <dd className={`tabular-nums ${g.full > 0.9 ? 'text-alert' : ''}`}>{g.says}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

// --- music

const BARS = Array.from({ length: 40 }, (_, i) => i)

function Music({ title, by }: View & { kind: 'music' }) {
  return (
    <section className="flex w-80 items-center gap-5">
      <svg viewBox="0 0 100 100" className="size-24 shrink-0" aria-hidden>
        <g className="turn" style={{ '--turn': '40s' } as React.CSSProperties}>
          {BARS.map((i) => (
            <g key={i} transform={`rotate(${i * 9} 50 50)`}>
              <rect
                x="49"
                y="3"
                width="2"
                height={10 + ((i * 7) % 9)}
                rx="1"
                className="beat fill-arc"
                style={{ animationDelay: `${-((i * 137) % 900)}ms` }}
              />
            </g>
          ))}
        </g>
        <circle cx="50" cy="50" r="22" fill="none" strokeWidth="1" className="stroke-glint" />
        <circle cx="50" cy="50" r="3" className="fill-glint" />
      </svg>
      <p className="min-w-0">
        <span className="glow line-clamp-2 text-xl leading-tight font-light">{title}</span>
        <span className="mt-1 block truncate text-sm text-muted">{by}</span>
      </p>
    </section>
  )
}

// --- whatever she put together herself

function Sheet({ title, look, rows }: View & { kind: 'sheet' }) {
  const [done, setDone] = useState<number[]>([])
  const told = useTold(rows.map((r) => r.label))
  const most = Math.max(1, ...rows.map((r) => r.amount ?? 0))
  return (
    <section className="w-80">
      <Heading>{title}</Heading>
      {look === 'steps' ? (
        <ol className="flex flex-col gap-1">
          {rows.map((r, i) => {
            const ticked = done.includes(i)
            return (
              <li key={i} data-told={told(i)}>
                <button
                  type="button"
                  aria-pressed={ticked}
                  onClick={() => setDone(ticked ? done.filter((d) => d !== i) : [...done, i])}
                  className="flex w-full items-start gap-3 rounded-lg py-1.5 text-left focus-visible:outline-2 focus-visible:outline-arc"
                >
                  <span
                    className={`grid size-7 shrink-0 place-items-center rounded-full border text-xs tabular-nums transition-colors duration-300 ${ticked ? 'border-arc bg-arc text-ink' : 'border-arc/60 text-glint'}`}
                  >
                    {ticked ? <Icon name="check" className="size-4" /> : i + 1}
                  </span>
                  <span
                    className={`pt-0.5 leading-snug transition-opacity ${ticked ? 'opacity-45' : ''}`}
                  >
                    {r.label}
                    {r.value && <span className="block text-sm text-muted">{r.value}</span>}
                  </span>
                </button>
              </li>
            )
          })}
        </ol>
      ) : (
        <dl className="flex flex-col gap-2.5">
          {rows.map((r, i) => (
            <div key={i} data-told={told(i)}>
              <div className="flex items-baseline justify-between gap-4">
                <dt className="text-sm text-muted">{r.label}</dt>
                <dd className="text-right leading-snug font-medium">{r.value || r.amount}</dd>
              </div>
              {look === 'bars' && (
                <svg
                  viewBox="0 0 100 2"
                  preserveAspectRatio="none"
                  className="mt-1 h-1 w-full"
                  aria-hidden
                >
                  <path d="M0 1H100" strokeWidth="2" className="stroke-line" />
                  <path
                    d={`M0 1H${((r.amount ?? 0) / most) * 100}`}
                    pathLength={1}
                    strokeWidth="2"
                    className="draw stroke-arc"
                  />
                </svg>
              )}
            </div>
          ))}
        </dl>
      )}
    </section>
  )
}

// --- what she has to say

function Ringing({ icon, urgent = false }: { icon: 'bell' | 'today'; urgent?: boolean }) {
  return (
    <span
      className={`relative grid size-14 shrink-0 place-items-center ${urgent ? 'text-alert' : 'text-glint'}`}
    >
      <svg
        viewBox="0 0 56 56"
        className="absolute inset-0"
        fill="none"
        stroke="currentColor"
        aria-hidden
      >
        <circle cx="28" cy="28" r="26" pathLength={1} strokeWidth="1.5" className="draw" />
        <circle
          cx="28"
          cy="28"
          r="21"
          strokeWidth="2"
          strokeDasharray="3 8"
          className="turn"
          opacity=".6"
        />
      </svg>
      <Icon name={icon} />
    </span>
  )
}

function Alert({ title, text, urgent }: Shape & { kind: 'alert' }) {
  return (
    <section
      role="alert"
      data-urgent={urgent || undefined}
      className="flex w-84 items-center gap-4"
    >
      <Ringing icon="today" urgent={urgent} />
      <p className="min-w-0">
        <span className="glow block text-xl leading-tight font-medium">{title}</span>
        <span className="mt-1 block text-sm">{text}</span>
      </p>
    </section>
  )
}

const ACTION =
  'min-h-9 rounded-full border border-arc/60 px-4 text-sm font-medium text-glint transition-colors hover:bg-arc/20 focus-visible:outline-2 focus-visible:outline-arc disabled:opacity-50'

function Reminder({ id, text, onDone }: Shape & { kind: 'reminder' } & { onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  async function finish() {
    setBusy(true)
    try {
      await theaApi.finishReminder(id)
      onDone()
    } catch {
      setFailed(true)
      setBusy(false)
    }
  }
  return (
    <section role="alert" className="flex w-84 items-center gap-4">
      <Ringing icon="bell" />
      <div className="min-w-0 flex-1">
        <p className="glow text-lg leading-snug font-medium">{text}</p>
        <div className="mt-2 flex items-center gap-3">
          <button type="button" disabled={busy} onClick={() => void finish()} className={ACTION}>
            Done
          </button>
          {failed && <span className="text-sm text-alert">That didn’t save.</span>}
        </div>
      </div>
    </section>
  )
}

function Offer({ name, text, onDone }: Shape & { kind: 'offer' } & { onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  async function answer(yes: boolean) {
    setBusy(true)
    setFailed(false)
    try {
      await (yes ? theaApi.runProtocol(name) : theaApi.declineProtocol())
      onDone()
    } catch {
      setFailed(true)
      setBusy(false)
    }
  }
  return (
    <section role="status" className="w-72">
      <p className="glow text-lg leading-snug font-light text-pretty">{text}</p>
      <div className="mt-3 flex items-center gap-3">
        <button type="button" disabled={busy} onClick={() => void answer(true)} className={ACTION}>
          Start
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void answer(false)}
          className="min-h-9 px-2 text-sm text-muted transition-colors hover:text-glint focus-visible:outline-2 focus-visible:outline-arc disabled:opacity-50"
        >
          Not now
        </button>
      </div>
      {failed && <p className="mt-2 text-sm text-alert">That didn’t work. Try again.</p>}
    </section>
  )
}

function Saved({ title, text }: Shape & { kind: 'saved' }) {
  return (
    <p role="status" className="flex max-w-80 items-center gap-3">
      <svg viewBox="0 0 40 40" className="size-9 shrink-0" fill="none" aria-hidden>
        <circle
          cx="20"
          cy="20"
          r="17"
          pathLength={1}
          strokeWidth="1.5"
          className="draw stroke-arc"
        />
        <path
          d="m13 20.5 5 5 9.5-10.5"
          pathLength={1}
          strokeWidth="2"
          className="draw stroke-glint"
        />
      </svg>
      <span className="min-w-0">
        <span className="block text-sm font-medium text-glint">{title}</span>
        {text && <span className="line-clamp-2 leading-snug">{text}</span>}
      </span>
    </p>
  )
}
