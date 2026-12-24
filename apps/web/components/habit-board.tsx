'use client'

import { useId, useState, type FormEvent } from 'react'

import { HabitRing, streakText } from '@/components/habit-ring'
import { LoadGate } from '@/components/load-gate'
import { theaApi, type Habit } from '@/lib/api-client'
import { formatDay } from '@/lib/dates'
import { play } from '@/lib/sound'
import { useHabitLog } from '@/lib/use-habit-log'
import { errorText, useLoaded } from '@/lib/use-loaded'

const WEEK = 7
const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'] as const
const SOME_DAYS = 'some days'
// Values are the phrases the agent understands (stats/aggregators.py parse_frequency).
const FREQUENCIES = [
  ['daily', 'Every day'],
  ['weekdays', 'Weekdays'],
  ['weekends', 'Weekends'],
  ['weekly', 'Once a week'],
  ['2 times a week', 'Twice a week'],
  ['3 times a week', '3 times a week'],
  ['4 times a week', '4 times a week'],
  [SOME_DAYS, 'Certain days'],
  ['anytime', 'Whenever'],
] as const

const byName = (a: Habit, b: Habit) => a.name.localeCompare(b.name)

export function HabitBoard() {
  const { data, setData, state, error, reload } = useLoaded(theaApi.habits)
  const [failed, setFailed] = useState('')
  const [adding, setAdding] = useState(false)
  const { log, notice, celebrating } = useHabitLog((habit: Habit) =>
    setData(
      (prev) => prev && { ...prev, items: prev.items.map((h) => (h.id === habit.id ? habit : h)) },
    ),
  )

  async function archive(habit: Habit) {
    setFailed('')
    try {
      await theaApi.archiveHabit(habit.id)
      play('remove')
      setData((prev) => prev && { ...prev, items: prev.items.filter((h) => h.id !== habit.id) })
    } catch (err) {
      setFailed(`${habit.name} is still here. ${errorText(err)}`)
    }
  }

  const habits = data?.items ?? []
  const showForm = data && (adding || habits.length === 0)
  return (
    <section className="flex flex-col gap-8 pt-6">
      <header className="flex flex-col gap-2 pr-14 lg:pr-0">
        <h1 className="text-3xl font-bold tracking-tight">Habits</h1>
        <p className="max-w-prose text-muted">
          Close a ring when it&rsquo;s done. The last week can still be changed, and a skipped day
          keeps your streak.
        </p>
      </header>
      {(notice || failed) && (
        <p role="alert" className="text-sm text-alert">
          {notice || failed}
        </p>
      )}
      {state !== 'ready' && <LoadGate state={state} error={error} onRetry={reload} />}
      {state !== 'unpaired' && habits.length > 0 && (
        <ul className="grid gap-4 xl:grid-cols-2 min-[112rem]:grid-cols-3">
          {habits.map((h) => (
            <HabitRow
              key={h.id}
              habit={h}
              celebrate={celebrating === h.id}
              onLog={(status, day) => void log(h, status, day)}
              onArchive={() => void archive(h)}
            />
          ))}
        </ul>
      )}
      {state !== 'unpaired' &&
        data &&
        (showForm ? (
          <AddHabit
            first={habits.length === 0}
            onAdded={(habit) => {
              setData((prev) => prev && { ...prev, items: [...prev.items, habit].sort(byName) })
              setAdding(false)
            }}
          />
        ) : (
          <button
            type="button"
            onClick={() => setAdding(true)}
            className="min-h-11 self-start rounded-full border border-line px-6 text-sm font-semibold transition-colors hover:border-arc focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc"
          >
            Add a habit
          </button>
        ))}
    </section>
  )
}

function HabitRow({
  habit,
  celebrate,
  onLog,
  onArchive,
}: {
  habit: Habit
  celebrate: boolean
  onLog: (status: 'done' | 'skipped' | null, day?: string) => void
  onArchive: () => void
}) {
  const [confirming, setConfirming] = useState(false)
  const week = habit.recent.slice(-WEEK)
  const today = week.at(-1)?.day
  const small =
    'min-h-11 px-1 font-semibold hover:text-glint focus-visible:outline-2 focus-visible:outline-arc'
  return (
    <li className="frame flex flex-col gap-2 px-6 py-5 sm:flex-row sm:items-center sm:gap-8">
      <div className="min-w-0 flex-1">
        <h2 className="text-lg font-semibold break-words">{habit.name}</h2>
        <p className="text-sm text-muted">
          {[habit.frequency, streakText(habit)].filter(Boolean).join('. ')}
        </p>
        <div className="flex flex-wrap items-center gap-x-4 text-xs text-muted">
          {confirming ? (
            <>
              <span className="text-text">Stop tracking it? Its history stays.</span>
              <button type="button" onClick={onArchive} className={`${small} text-alert`}>
                Stop tracking
              </button>
              <button type="button" onClick={() => setConfirming(false)} className={small}>
                Keep
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={() => onLog(habit.today === 'skipped' ? null : 'skipped')}
                className={small}
              >
                {habit.today === 'skipped' ? 'Undo skip' : 'Skip today'}
              </button>
              <button type="button" onClick={() => setConfirming(true)} className={small}>
                Stop tracking
              </button>
            </>
          )}
        </div>
      </div>
      <ol className="flex justify-between sm:justify-start sm:gap-1">
        {week.map((d) => (
          <li key={d.day} className="flex flex-col items-center">
            <span
              aria-hidden
              className={`text-xs ${d.day === today ? 'font-semibold text-glint' : 'text-muted'}`}
            >
              {d.day === today ? 'Today' : formatDay(d.day, { weekday: 'short' })}
            </span>
            <HabitRing
              label={`${habit.name}, ${d.day === today ? 'today' : formatDay(d.day, { weekday: 'long' })}`}
              status={d.status}
              due={d.due}
              size={d.day === today ? 'large' : 'small'}
              celebrate={celebrate && d.day === today}
              onToggle={() => onLog(d.status === 'done' ? null : 'done', d.day)}
            />
          </li>
        ))}
      </ol>
    </li>
  )
}

function AddHabit({ first, onAdded }: { first: boolean; onAdded: (habit: Habit) => void }) {
  const id = useId()
  const [name, setName] = useState('')
  const [frequency, setFrequency] = useState<string>('daily')
  const [days, setDays] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const missingDays = frequency === SOME_DAYS && days.length === 0

  async function submit(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    setError('')
    try {
      const when =
        frequency === SOME_DAYS ? DAYS.filter((d) => days.includes(d)).join(', ') : frequency
      const habit = await theaApi.createHabit(name.trim(), when)
      play('confirm')
      onAdded(habit)
      setName('')
    } catch (err) {
      setError(errorText(err))
    } finally {
      setSaving(false)
    }
  }

  const field =
    'min-h-11 rounded-xl border border-line bg-panel px-4 text-base focus:border-arc focus:outline-none'
  return (
    <form
      onSubmit={(e) => void submit(e)}
      className="flex flex-col gap-5 rounded-[var(--radius-card)] border border-line bg-panel/50 p-5"
    >
      <h2 className="text-lg font-semibold">{first ? 'Start your first habit' : 'Add a habit'}</h2>
      <div className="flex flex-col gap-4 sm:flex-row">
        <div className="flex flex-1 flex-col gap-1.5">
          <label htmlFor={`${id}-name`} className="text-sm text-muted">
            What
          </label>
          <input
            id={`${id}-name`}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Read before bed"
            maxLength={100}
            className={`${field} placeholder:text-muted/70`}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-often`} className="text-sm text-muted">
            How often
          </label>
          <select
            id={`${id}-often`}
            value={frequency}
            onChange={(e) => setFrequency(e.target.value)}
            className={field}
          >
            {FREQUENCIES.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
      </div>
      {frequency === SOME_DAYS && (
        <div role="group" aria-label="Which days" className="flex flex-wrap gap-2">
          {DAYS.map((d) => (
            <button
              key={d}
              type="button"
              aria-pressed={days.includes(d)}
              onClick={() =>
                setDays((prev) => (prev.includes(d) ? prev.filter((x) => x !== d) : [...prev, d]))
              }
              className={`min-h-11 min-w-11 rounded-full border px-3 text-sm capitalize transition-colors focus-visible:outline-2 focus-visible:outline-arc ${
                days.includes(d) ? 'border-arc bg-arc/20 text-glint' : 'border-line text-muted'
              }`}
            >
              {d}
            </button>
          ))}
        </div>
      )}
      {error && (
        <p role="alert" className="text-sm text-alert">
          {error}
        </p>
      )}
      <button
        type="submit"
        disabled={saving || !name.trim() || missingDays}
        className="min-h-11 self-start rounded-full bg-arc px-6 text-sm font-semibold text-ink transition-opacity focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40"
      >
        {saving ? 'Adding' : 'Add habit'}
      </button>
    </form>
  )
}
