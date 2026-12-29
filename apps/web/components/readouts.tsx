'use client'

import Link from 'next/link'

import { Icon, type IconName } from '@/components/icons'
import { theaApi } from '@/lib/api-client'
import { formatTime } from '@/lib/dates'
import { useLoaded } from '@/lib/use-loaded'
import { useNow } from '@/lib/use-now'

/** The time and date, large, over the orb. */
export function Clock() {
  const now = useNow()
  return (
    <p className="flex min-h-16 flex-col" suppressHydrationWarning>
      <span className="text-5xl font-light tracking-tight tabular-nums xl:text-6xl">
        {now &&
          new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' }).format(now)}
      </span>
      <span className="text-muted">
        {now &&
          new Intl.DateTimeFormat(undefined, {
            weekday: 'long',
            day: 'numeric',
            month: 'long',
          }).format(now)}
      </span>
    </p>
  )
}

/** What she's keeping an eye on: the next thing on, reminders, habits and projects, live. */
export function Readouts() {
  const today = useLoaded(theaApi.today)
  const projects = useLoaded(theaApi.projects)
  const now = useNow(30_000)
  const day = today.data
  if (!day || today.state === 'unpaired') return null

  const time = now?.getTime() ?? 0
  const event = day.agenda.items.find((i) => !i.allDay && Date.parse(i.end) > time)
  const running = event && Date.parse(event.start) <= time
  const reminder = day.reminders[0]
  const due = day.habits.filter((h) => h.due || h.today === 'done')
  const done = due.filter((h) => h.today === 'done').length
  const tiles = projects.data?.items ?? []
  const broken = tiles.filter((p) => p.health === 'problem')

  return (
    <ul className="grid grid-cols-2 gap-3 2xl:grid-cols-[repeat(auto-fit,minmax(11rem,1fr))]">
      <Readout
        href="/today"
        icon="today"
        label={running ? `On now, until ${formatTime(event.end)}` : 'Next'}
        value={
          event
            ? running
              ? event.title
              : `${formatTime(event.start)} ${event.title}`
            : day.agenda.state === 'ok'
              ? 'Nothing else today'
              : 'Calendar not connected'
        }
        lit={Boolean(running)}
      />
      {reminder && (
        <Readout
          href="/today"
          icon="bell"
          label={day.reminders.length > 1 ? `${day.reminders.length} reminders` : 'Reminder'}
          value={`${formatTime(reminder.dueAt)} ${reminder.text}`}
          lit={Date.parse(reminder.dueAt) <= time}
        />
      )}
      <Readout
        href="/tasks"
        icon="tasks"
        label={day.tasks.length > 1 ? `${day.tasks.length} tasks for today` : 'Task for today'}
        value={day.tasks[0]?.title ?? 'All clear'}
      />
      <Readout
        href="/habits"
        icon="habits"
        label="Habits"
        value={due.length ? `${done} of ${due.length} done` : 'None due today'}
      >
        {due.length > 0 && (
          <span aria-hidden className="mt-1 flex gap-1">
            {due.map((h) => (
              <span
                key={h.id}
                className={`h-1 flex-1 rounded-full ${h.today === 'done' ? 'bg-arc shadow-[0_0_8px_var(--color-arc)]' : 'bg-line'}`}
              />
            ))}
          </span>
        )}
      </Readout>
      <Readout
        href="/stats"
        icon="health"
        label="Projects"
        value={
          broken.length
            ? `${broken[0].name} needs a look`
            : tiles.length
              ? `All ${tiles.length} fine`
              : projects.state === 'loading'
                ? 'Checking'
                : 'None connected'
        }
        alert={broken.length > 0}
      />
    </ul>
  )
}

function Readout({
  href,
  icon,
  label,
  value,
  lit = false,
  alert = false,
  children,
}: {
  href: string
  icon: IconName
  label: string
  value: string
  lit?: boolean
  alert?: boolean
  children?: React.ReactNode
}) {
  return (
    <li className="min-w-0">
      <Link
        href={href}
        className="flex h-full items-start gap-3 rounded-xl border border-line bg-panel/60 px-4 py-3 backdrop-blur-sm transition-colors hover:border-arc/60 focus-visible:outline-2 focus-visible:outline-arc"
      >
        <Icon
          name={icon}
          className={`mt-0.5 size-5 shrink-0 ${alert ? 'text-alert' : lit ? 'text-glint' : 'text-arc'}`}
        />
        <span className="min-w-0 flex-1">
          <span className="block text-xs text-muted">{label}</span>
          <span
            className={`line-clamp-2 text-sm font-medium break-words ${alert ? 'text-alert' : ''}`}
          >
            {value}
          </span>
          {children}
        </span>
      </Link>
    </li>
  )
}
