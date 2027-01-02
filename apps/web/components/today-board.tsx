'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'

import { Columns } from '@/components/columns'
import { DayDial } from '@/components/day-dial'
import { HabitRing, streakText } from '@/components/habit-ring'
import { JobCard } from '@/components/job-card'
import { LoadGate } from '@/components/load-gate'
import { ProjectTiles } from '@/components/project-tiles'
import { ReminderList } from '@/components/reminder-list'
import { TodayTasks } from '@/components/today-tasks'
import { theaApi, type AgendaItem, type Habit, type Today } from '@/lib/api-client'
import { formatDay, formatTime } from '@/lib/dates'
import { useHabitLog } from '@/lib/use-habit-log'
import { useJobs } from '@/lib/use-jobs'
import { useLoaded } from '@/lib/use-loaded'

const LINK = 'font-semibold text-arc underline-offset-4 hover:underline'

/** What she's working on in the background, the newest first. */
function JobList() {
  const jobs = useJobs().toReversed()
  if (jobs.length === 0) return null
  return (
    <section aria-labelledby="jobs" className="flex flex-col gap-3">
      <h2 id="jobs" className="text-lg font-semibold">
        In the background
      </h2>
      <Columns
        items={jobs.map((job) => ({
          key: job.id,
          tall: 1,
          card: (
            <div className="frame p-6">
              <JobCard job={job} />
            </div>
          ),
        }))}
      />
    </section>
  )
}

/** The daily glance: what's on, what's left to do, what's new. */
export function TodayBoard() {
  const { data, setData, state, error, reload } = useLoaded(theaApi.today)
  const { log, notice, celebrating } = useHabitLog((habit: Habit) =>
    setData(
      (prev) =>
        prev && { ...prev, habits: prev.habits.map((h) => (h.id === habit.id ? habit : h)) },
    ),
  )

  return (
    <section className="flex flex-col gap-8 pt-6">
      <header className="flex min-h-9 flex-col gap-1 pr-14 lg:pr-0">
        <h1 className="text-3xl font-bold tracking-tight">
          {data
            ? formatDay(data.date, { weekday: 'long', day: 'numeric', month: 'long' })
            : 'Today'}
        </h1>
        {data && <p className="text-muted">{glance(data)}</p>}
      </header>
      {state !== 'unpaired' && <JobList />}
      {(state !== 'ready' || !data) && (
        <LoadGate state={state} error={error} onRetry={reload} rows={4} />
      )}
      {data && state !== 'unpaired' && (
        <Columns
          items={[
            {
              key: 'dial',
              tall: 9,
              card: (
                <div className="frame p-6">
                  <DayDial items={data.agenda.items} reminders={data.reminders} />
                </div>
              ),
            },
            {
              key: 'todo',
              tall: 5 + data.tasks.length + data.habits.length,
              card: (
                <div className="frame divide-y divide-line px-6">
                  <TodayTasks
                    tasks={data.tasks}
                    today={data.date}
                    onChange={(change) =>
                      setData((prev) => prev && { ...prev, tasks: change(prev.tasks) })
                    }
                  />
                  <section aria-labelledby="habits" className="flex flex-col gap-3 py-6">
                    <div className="flex items-baseline justify-between gap-3">
                      <h2 id="habits" className="text-lg font-semibold">
                        Habits
                      </h2>
                      <Link href="/habits" className={`text-sm ${LINK}`}>
                        All habits
                      </Link>
                    </div>
                    {notice && (
                      <p role="alert" className="text-sm text-alert">
                        {notice}
                      </p>
                    )}
                    {data.habits.length === 0 ? (
                      <p className="text-muted">Nothing due today.</p>
                    ) : (
                      <ul className="flex flex-col gap-1">
                        {data.habits.map((h) => (
                          <li key={h.id} className="flex items-center gap-3">
                            <HabitRing
                              label={h.name}
                              status={h.today}
                              due={h.due}
                              celebrate={celebrating === h.id}
                              onToggle={() => void log(h, h.today === 'done' ? null : 'done')}
                            />
                            <div className="min-w-0">
                              <p className={h.today === 'done' ? 'text-muted' : ''}>{h.name}</p>
                              <p className="text-xs text-muted">{streakText(h)}</p>
                            </div>
                          </li>
                        ))}
                      </ul>
                    )}
                  </section>
                </div>
              ),
            },
            {
              key: 'agenda',
              tall: 3 + data.agenda.items.length,
              card: (
                <section aria-labelledby="agenda" className="frame flex flex-col gap-4 p-6">
                  <h2 id="agenda" className="text-lg font-semibold">
                    Agenda
                  </h2>
                  <Agenda agenda={data.agenda} />
                </section>
              ),
            },
            {
              key: 'reminders',
              tall: data.reminders.length && 2 + data.reminders.length,
              card: (
                <ReminderList
                  reminders={data.reminders}
                  onChange={(change) =>
                    setData((prev) => prev && { ...prev, reminders: change(prev.reminders) })
                  }
                />
              ),
            },
            ...(data.news.length
              ? [
                  {
                    key: 'news',
                    tall: 2 + data.news.length,
                    card: (
                      <section aria-labelledby="news" className="frame flex flex-col gap-3 p-6">
                        <h2 id="news" className="text-lg font-semibold">
                          New on your accounts
                        </h2>
                        <ul className="flex flex-col gap-2 text-sm text-muted">
                          {data.news.map((line) => (
                            <li key={line} className="break-words">
                              {line}
                            </li>
                          ))}
                        </ul>
                      </section>
                    ),
                  },
                ]
              : []),
            { key: 'projects', tall: 4, card: <ProjectTiles className="frame p-6" /> },
          ]}
        />
      )}
    </section>
  )
}

function glance({ agenda, habits, tasks }: Today): string {
  const bits = []
  const events = agenda.items.length
  if (agenda.state === 'ok')
    bits.push(events ? `${events} ${events === 1 ? 'thing' : 'things'} on` : 'A clear calendar')
  if (tasks.length) bits.push(`${tasks.length} ${tasks.length === 1 ? 'task' : 'tasks'} for today`)
  const left = habits.filter((h) => h.due && h.today === null).length
  if (left) bits.push(`${left} ${left === 1 ? 'habit' : 'habits'} to go`)
  else if (habits.some((h) => h.today === 'done')) bits.push('habits all done')
  const text = bits.join(', ')
  return text && `${text[0].toUpperCase()}${text.slice(1)}.`
}

function Agenda({ agenda }: { agenda: Today['agenda'] }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000)
    return () => window.clearInterval(timer)
  }, [])

  if (agenda.state === 'not_connected')
    return (
      <p className="text-muted">
        <Link href="/settings#accounts" className={LINK}>
          Connect Google Calendar
        </Link>{' '}
        to see your day here.
      </p>
    )
  if (agenda.state === 'unavailable')
    return <p className="text-alert">Your calendar didn&rsquo;t answer. Check it in Settings.</p>

  const allDay = agenda.items.filter((i) => i.allDay)
  const timed = agenda.items.filter((i) => !i.allDay)
  const next = timed.findIndex((i) => new Date(i.end).getTime() > now)
  return (
    <div className="flex flex-col gap-4">
      {allDay.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {allDay.map((i, n) => (
            <li
              key={n}
              className="rounded-full border border-arc/30 bg-arc/10 px-3 py-1 text-sm text-glint"
            >
              <span className="sr-only">All day: </span>
              {i.title}
            </li>
          ))}
        </ul>
      )}
      {timed.length === 0 ? (
        <p className="text-muted">Nothing scheduled. The day is yours.</p>
      ) : (
        <ol className="relative flex flex-col border-l border-line">
          {timed.map((i, n) => (
            <AgendaRow key={n} item={i} now={now} isNext={n === next} />
          ))}
        </ol>
      )}
    </div>
  )
}

function AgendaRow({ item, now, isNext }: { item: AgendaItem; now: number; isNext: boolean }) {
  const past = new Date(item.end).getTime() <= now
  const running = !past && new Date(item.start).getTime() <= now
  return (
    <li className={`relative flex flex-col gap-0.5 py-3 pl-6 ${past ? 'text-muted' : ''}`}>
      <span
        aria-hidden
        className={`absolute top-5 -left-[5px] size-2.5 rounded-full ${
          running
            ? 'bg-glint shadow-[0_0_14px_var(--color-arc)]'
            : past
              ? 'bg-line'
              : isNext
                ? 'bg-arc shadow-[0_0_10px_var(--color-arc)]'
                : 'border border-arc bg-ink'
        }`}
      />
      <p className={isNext ? 'text-lg font-semibold' : 'font-medium'}>{item.title}</p>
      <p className="text-sm text-muted">
        {formatTime(item.start)} to {formatTime(item.end)}
        {running && <span className="ml-2 text-glint">Now</span>}
      </p>
      {item.location && <p className="text-sm break-words text-muted">{item.location}</p>}
    </li>
  )
}
