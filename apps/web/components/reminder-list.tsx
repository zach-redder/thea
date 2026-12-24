'use client'

import { useEffect, useRef, useState } from 'react'

import { theaApi, type Reminder } from '@/lib/api-client'
import { formatDay, formatTime } from '@/lib/dates'
import { play } from '@/lib/sound'
import { errorText } from '@/lib/use-loaded'

const byTime = (a: Reminder, b: Reminder) => Date.parse(a.dueAt) - Date.parse(b.dueAt)

/** What THEA was asked to remind about today. Shows nothing when there's nothing. */
export function ReminderList({
  reminders,
  onChange,
}: {
  reminders: Reminder[]
  onChange: (change: (current: Reminder[]) => Reminder[]) => void
}) {
  const [notice, setNotice] = useState('')
  const [now, setNow] = useState(() => Date.now())
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 15_000)
    return () => window.clearInterval(timer)
  }, [])

  async function finish(reminder: Reminder) {
    setNotice('')
    onChange((current) => current.filter((r) => r.id !== reminder.id))
    heading.current?.focus() // the button that had focus is gone
    try {
      await theaApi.finishReminder(reminder.id)
      play('confirm')
    } catch (err) {
      onChange((current) => [...current, reminder].sort(byTime))
      setNotice(`${reminder.text} wasn’t ticked off. ${errorText(err)}`)
    }
  }

  if (reminders.length === 0) return null
  return (
    <section aria-labelledby="reminders" className="frame flex flex-col gap-3 p-6">
      <h2 id="reminders" ref={heading} tabIndex={-1} className="text-lg font-semibold outline-none">
        Reminders
      </h2>
      {notice && (
        <p role="alert" className="text-sm text-alert">
          {notice}
        </p>
      )}
      <ul className="flex flex-col gap-1">
        {reminders.map((r) => (
          <li key={r.id} className="flex items-center gap-3">
            <button
              type="button"
              aria-label={`Tick off ${r.text}`}
              onClick={() => void finish(r)}
              className="group grid size-11 shrink-0 place-items-center rounded-full focus-visible:outline-2 focus-visible:outline-arc"
            >
              <span className="size-6 rounded-full border-2 border-arc/50 transition-colors duration-300 group-hover:border-arc group-hover:bg-arc/30 group-active:bg-arc" />
            </button>
            <div className="min-w-0">
              <p className="break-words">{r.text}</p>
              <p className={`text-xs ${Date.parse(r.dueAt) <= now ? 'text-glint' : 'text-muted'}`}>
                {dueText(r.dueAt, now)}
              </p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

function dueText(dueAt: string, now: number): string {
  const due = new Date(dueAt)
  const time = formatTime(dueAt)
  if (due.getTime() > now) return time
  if (due.toDateString() === new Date(now).toDateString()) return `Was due at ${time}`
  const day = `${due.getFullYear()}-${String(due.getMonth() + 1).padStart(2, '0')}-${String(due.getDate()).padStart(2, '0')}`
  return `Was due ${formatDay(day, { weekday: 'short', day: 'numeric', month: 'short' })}, ${time}`
}
