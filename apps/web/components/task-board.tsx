'use client'

import { useId, useState, type FormEvent, type ReactNode } from 'react'

import { Check } from '@/components/check'
import { DateField } from '@/components/date-field'
import { FocusHow, type How } from '@/components/focus-how'
import { FocusNow } from '@/components/focus-now'
import { LoadGate } from '@/components/load-gate'
import { Select } from '@/components/select'
import { TaskRow } from '@/components/task-row'
import { theaApi, type Task, type TaskDetails } from '@/lib/api-client'
import { formatDay } from '@/lib/dates'
import { play } from '@/lib/sound'
import { focusWith, kindOf, split, WHEN, whenFor, type When, type WhenKind } from '@/lib/tasks'
import { errorText, reloadAll, useLoaded } from '@/lib/use-loaded'
import { useTasks } from '@/lib/use-tasks'

const AT_FIRST = 5 // of what's saved for later
const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'] as const
const FIELD =
  'min-h-11 w-full rounded-xl border border-line bg-panel px-4 text-base placeholder:text-muted/70 focus:border-arc focus:outline-none'
const MAIN_BUTTON =
  'min-h-11 rounded-full bg-arc px-6 text-sm font-semibold text-ink transition-opacity focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40'
const QUIET_BUTTON =
  'min-h-11 px-3 text-sm font-semibold hover:text-glint focus-visible:outline-2 focus-visible:outline-arc'

/** Today's list first. What's saved for later stands beside it until its day comes, or he pulls it in. */
export function TaskBoard() {
  const { data, setData, state, error, reload } = useLoaded(theaApi.tasks)
  const { settle, notice } = useTasks(setData)
  const [open, setOpen] = useState<number | null>(null)
  const focus = useLoaded(theaApi.focus)
  const [how, setHow] = useState<How>({ minutes: null, hardcore: false })
  const [refused, setRefused] = useState('')
  const session = focus.data?.session ?? null
  const inFocus = session?.tasks.map((t) => t.id) ?? []

  async function attempt(work: () => Promise<void>) {
    setRefused('')
    try {
      await work()
      play('confirm')
    } catch (err) {
      setRefused(errorText(err))
    }
  }
  const start = (task: Task) =>
    attempt(async () => {
      const next = focusWith(session, task.id, how.minutes, new Date())
      focus.setData(await theaApi.startFocus(next.taskIds, next.minutes, !session && how.hardcore))
    })
  const pullIn = (task: Task, today: string) =>
    attempt(async () => {
      await theaApi.updateTask(task.id, { dueOn: today })
      reloadAll()
    })

  const rows = (tasks: Task[], today: string, action?: (task: Task) => ReactNode) => (
    <ul className="flex flex-col gap-1">
      {tasks.map((t) => (
        <TaskRow
          key={t.id}
          task={t}
          today={today}
          onSettle={(task, to) => void settle(task, to)}
          onOpen={
            t.state === 'open' ? () => setOpen((was) => (was === t.id ? null : t.id)) : undefined
          }
          open={open === t.id}
          action={t.state === 'open' && action?.(t)}
        >
          {open === t.id && t.state === 'open' && (
            <EditTask
              task={t}
              today={today}
              onClose={() => setOpen(null)}
              onRemove={() => {
                setOpen(null)
                void settle(t, 'removed')
              }}
            />
          )}
        </TaskRow>
      ))}
    </ul>
  )
  const focusOn = (t: Task) =>
    focus.data &&
    !session?.locked &&
    !inFocus.includes(t.id) && (
      <button
        type="button"
        aria-label={session ? `Add ${t.title} to the session` : `Focus on ${t.title}`}
        onClick={() => void start(t)}
        className={`${QUIET_BUTTON} shrink-0 text-arc`}
      >
        {session ? 'Add' : how.hardcore ? 'Lock in' : 'Focus'}
      </button>
    )

  const lists = data && split(data)
  return (
    <section className="flex flex-col gap-6 pt-6">
      <h1 className="text-3xl font-bold tracking-tight">Tasks</h1>
      {(notice || refused) && (
        <p role="alert" className="text-sm text-alert">
          {notice || refused}
        </p>
      )}
      {state !== 'ready' && <LoadGate state={state} error={error} onRetry={reload} />}
      {state !== 'unpaired' && data && lists && (
        <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
          <section aria-labelledby="today" className="frame flex min-w-0 flex-col gap-5 p-6">
            <Progress day={data.today} left={lists.today.length} done={data.done.length} />
            <AddTask today={data.today} />
            {rows(lists.today, data.today, focusOn)}
            {data.done.length > 0 && (
              <div className="flex flex-col gap-1 border-t border-line pt-4">
                <h3 className="text-sm text-muted">Done today</h3>
                {rows(data.done, data.today)}
              </div>
            )}
          </section>
          <div className="flex min-w-0 flex-col gap-5">
            {session ? (
              <section className="frame p-6">
                <FocusNow session={session} onChange={focus.setData} />
              </section>
            ) : (
              focus.data && (
                <section aria-labelledby="focus" className="frame flex flex-col gap-3 p-6">
                  <h2 id="focus" className="text-lg font-semibold">
                    Focus session
                  </h2>
                  <p className="text-sm text-muted">
                    Press {how.hardcore ? 'Lock in' : 'Focus'} on a task and what doesn’t belong to
                    it goes out of the way.
                  </p>
                  <FocusHow how={how} onChange={setHow} />
                  {!focus.data.browser && (
                    <p className="text-sm text-muted">
                      The browser on your PC isn’t connected, so tabs stay open. On its extensions
                      page, turn on developer mode, choose Load unpacked and pick the folder
                      apps/browser of THEA.
                    </p>
                  )}
                </section>
              )
            )}
            {lists.later.length > 0 && (
              <section aria-labelledby="later" className="frame flex flex-col gap-4 p-6">
                <h2 id="later" className="text-lg font-semibold">
                  Saved for later
                </h2>
                {lists.later.map((group) => (
                  <Later key={group.title} title={group.title} tasks={group.tasks}>
                    {(tasks) =>
                      rows(
                        tasks,
                        data.today,
                        (t) =>
                          !t.repeats && (
                            <button
                              type="button"
                              aria-label={`Do ${t.title} today`}
                              onClick={() => void pullIn(t, data.today)}
                              className={`${QUIET_BUTTON} shrink-0 text-arc`}
                            >
                              Do today
                            </button>
                          ),
                      )
                    }
                  </Later>
                ))}
              </section>
            )}
          </div>
        </div>
      )}
    </section>
  )
}

/** The day and how far through it he is. */
function Progress({ day, left, done }: { day: string; left: number; done: number }) {
  const all = left + done
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 id="today" className="text-2xl font-semibold tracking-tight">
          Today
          <span className="ml-3 text-base font-normal text-muted">
            {formatDay(day, { weekday: 'long', day: 'numeric', month: 'long' })}
          </span>
        </h2>
        <p className="text-sm text-glint tabular-nums">
          {all === 0 ? 'Nothing yet' : left === 0 ? 'All done' : `${done} of ${all} done`}
        </p>
      </div>
      <div
        role="progressbar"
        aria-label="Done today"
        aria-valuemin={0}
        aria-valuemax={all}
        aria-valuenow={done}
        className="h-1 rounded-full bg-line"
      >
        <div
          className="h-full rounded-full bg-arc shadow-[0_0_12px_var(--color-arc)] transition-[width] duration-700"
          style={{ width: `${all ? (done / all) * 100 : 0}%` }}
        />
      </div>
    </div>
  )
}

/** A group that's kept short until he wants it all. */
function Later({
  title,
  tasks,
  children,
}: {
  title: string
  tasks: Task[]
  children: (tasks: Task[]) => ReactNode
}) {
  const [all, setAll] = useState(false)
  const more = tasks.length - AT_FIRST
  return (
    <div className="flex flex-col gap-1">
      <h3 className="text-sm text-muted">{title}</h3>
      {children(all ? tasks : tasks.slice(0, AT_FIRST))}
      {more > 0 && (
        <button
          type="button"
          aria-expanded={all}
          onClick={() => setAll(!all)}
          className={`${QUIET_BUTTON} self-start text-muted`}
        >
          {all ? 'Show fewer' : `Show ${more} more`}
        </button>
      )}
    </div>
  )
}

function AddTask({ today }: { today: string }) {
  const [title, setTitle] = useState('')
  const [when, setWhen] = useState<When>(() => whenFor('today', today))
  const [added, setAdded] = useState(0)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  async function submit(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    setError('')
    try {
      await theaApi.createTask({ title: title.trim(), ...when })
      play('confirm')
      setTitle('')
      setWhen(whenFor('today', today))
      setAdded((n) => n + 1)
      reloadAll()
    } catch (err) {
      setError(errorText(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start gap-3">
        <input
          aria-label="New task"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="What needs doing today?"
          maxLength={200}
          className={`${FIELD} min-w-48 flex-1`}
        />
        <WhenPicker key={added} value={when} today={today} onChange={setWhen} />
        <button type="submit" disabled={saving || !title.trim()} className={MAIN_BUTTON}>
          {saving ? 'Adding' : 'Add'}
        </button>
      </div>
      {error && (
        <p role="alert" className="text-sm text-alert">
          {error}
        </p>
      )}
    </form>
  )
}

/** Today, another day, or coming back on certain days. */
function WhenPicker({
  value,
  today,
  onChange,
}: {
  value: When
  today: string
  onChange: (value: When) => void
}) {
  // Kept apart: "On a day" begins at tomorrow, and mustn't turn into it.
  const [kind, setKind] = useState<WhenKind>(() => kindOf(value, today))
  const days = kind === 'days' ? (value.repeats ?? '').split(/,\s*/) : []
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Select
        label="When"
        value={kind}
        options={WHEN}
        onChange={(to) => {
          setKind(to)
          onChange(whenFor(to, today))
        }}
        className="w-40"
      />
      {kind === 'day' && (
        <DateField
          label="Which day"
          value={value.dueOn ?? ''}
          today={today}
          onChange={(dueOn) => onChange({ dueOn, repeats: null })}
          className="w-44"
        />
      )}
      {kind === 'days' && (
        <div role="group" aria-label="Which days" className="flex flex-wrap gap-2">
          {DAYS.map((d) => (
            <button
              key={d}
              type="button"
              aria-pressed={days.includes(d)}
              onClick={() => {
                const now = DAYS.filter((x) => (x === d ? !days.includes(d) : days.includes(x)))
                if (now.length) onChange({ dueOn: null, repeats: now.join(', ') })
              }}
              className={`min-h-11 min-w-11 rounded-full border px-3 text-sm capitalize transition-colors focus-visible:outline-2 focus-visible:outline-arc ${
                days.includes(d) ? 'border-arc bg-arc/20 text-glint' : 'border-line text-muted'
              }`}
            >
              {d}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function EditTask({
  task,
  today,
  onClose,
  onRemove,
}: {
  task: Task
  today: string
  onClose: () => void
  onRemove: () => void
}) {
  const id = useId()
  const [title, setTitle] = useState(task.title)
  const [notes, setNotes] = useState(task.notes ?? '')
  const [project, setProject] = useState(task.project ?? '')
  const [minutes, setMinutes] = useState(task.minutes?.toString() ?? '')
  const [important, setImportant] = useState(task.important)
  const [when, setWhen] = useState<When>({ dueOn: task.dueOn, repeats: task.repeats })
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  async function submit(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    setError('')
    const change: TaskDetails = {
      title: title.trim(),
      notes: notes.trim() || null,
      project: project.trim() || null,
      minutes: minutes ? Number(minutes) : null,
      important,
      ...when,
    }
    try {
      await theaApi.updateTask(task.id, change)
      play('confirm')
      reloadAll()
      onClose()
    } catch (err) {
      setError(errorText(err))
      setSaving(false)
    }
  }

  const label = 'text-sm text-muted'
  return (
    <form
      onSubmit={(e) => void submit(e)}
      className="my-2 ml-3 flex flex-col gap-4 border-l border-arc/30 pl-5"
    >
      <label className="flex flex-col gap-1.5" htmlFor={`${id}-title`}>
        <span className={label}>What</span>
        <input
          id={`${id}-title`}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          maxLength={200}
          className={FIELD}
        />
      </label>
      <WhenPicker value={when} today={today} onChange={setWhen} />
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="flex flex-col gap-1.5" htmlFor={`${id}-project`}>
          <span className={label}>Project</span>
          <input
            id={`${id}-project`}
            value={project}
            onChange={(e) => setProject(e.target.value)}
            maxLength={100}
            className={FIELD}
          />
        </label>
        <label className="flex flex-col gap-1.5" htmlFor={`${id}-minutes`}>
          <span className={label}>Minutes it takes</span>
          <input
            id={`${id}-minutes`}
            type="number"
            min={1}
            max={1440}
            value={minutes}
            onChange={(e) => setMinutes(e.target.value)}
            className={FIELD}
          />
        </label>
      </div>
      <label className="flex flex-col gap-1.5" htmlFor={`${id}-notes`}>
        <span className={label}>Notes</span>
        <textarea
          id={`${id}-notes`}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          rows={2}
          maxLength={1000}
          className={`${FIELD} py-3`}
        />
      </label>
      <Check on={important} onChange={setImportant}>
        Matters more than the rest
      </Check>
      {task.sourceUrl && (
        <a
          href={task.sourceUrl}
          target="_blank"
          rel="noreferrer"
          className="self-start text-sm font-semibold text-arc underline-offset-4 hover:underline"
        >
          See it on {task.source}
        </a>
      )}
      {error && (
        <p role="alert" className="text-sm text-alert">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <button type="submit" disabled={saving || !title.trim()} className={MAIN_BUTTON}>
          {saving ? 'Saving' : 'Save'}
        </button>
        <button type="button" onClick={onClose} className={`${QUIET_BUTTON} text-muted`}>
          Cancel
        </button>
        <button type="button" onClick={onRemove} className={`${QUIET_BUTTON} text-alert`}>
          Remove
        </button>
      </div>
    </form>
  )
}
