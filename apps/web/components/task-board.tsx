'use client'

import { useId, useState, type FormEvent, type ReactNode } from 'react'

import { FocusNow } from '@/components/focus-now'
import { LoadGate } from '@/components/load-gate'
import { TaskRow } from '@/components/task-row'
import { theaApi, type Task, type TaskDetails, type TaskList } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { focusWith, grouped, LENGTHS } from '@/lib/tasks'
import { errorText, reloadAll, useLoaded } from '@/lib/use-loaded'
import { useTasks } from '@/lib/use-tasks'

const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'] as const
const FIELD =
  'min-h-11 w-full rounded-xl border border-line bg-panel px-4 text-base placeholder:text-muted/70 focus:border-arc focus:outline-none'
const MAIN_BUTTON =
  'min-h-11 rounded-full bg-arc px-6 text-sm font-semibold text-ink transition-opacity focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40'
const QUIET_BUTTON =
  'min-h-11 px-3 text-sm font-semibold hover:text-glint focus-visible:outline-2 focus-visible:outline-arc'

export function TaskBoard() {
  const { data, setData, state, error, reload } = useLoaded(theaApi.tasks)
  const { settle, notice } = useTasks(setData)
  const [open, setOpen] = useState<number | null>(null)
  const focus = useLoaded(theaApi.focus)
  const [minutes, setMinutes] = useState<number | null>(null)
  const [refused, setRefused] = useState('')
  const [hardcore, setHardcore] = useState(false)
  const session = focus.data?.session ?? null
  const inFocus = session?.tasks.map((t) => t.id) ?? []

  async function start(task: Task) {
    setRefused('')
    try {
      const next = focusWith(session, task.id, minutes, new Date())
      focus.setData(await theaApi.startFocus(next.taskIds, next.minutes, !session && hardcore))
      play('confirm')
    } catch (err) {
      setRefused(errorText(err))
    }
  }

  const rows = (tasks: Task[], today: string) => (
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
          action={
            t.state === 'open' &&
            focus.data &&
            !session?.locked &&
            !inFocus.includes(t.id) && (
              <button
                type="button"
                aria-label={session ? `Add ${t.title} to the session` : `Focus on ${t.title}`}
                onClick={() => void start(t)}
                className={`${QUIET_BUTTON} shrink-0 text-arc`}
              >
                {session ? 'Add' : hardcore ? 'Lock in' : 'Focus'}
              </button>
            )
          }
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

  return (
    <section className="flex flex-col gap-8 pt-6">
      <header className="flex flex-col gap-2 pr-14 lg:pr-0">
        <h1 className="text-3xl font-bold tracking-tight">Tasks</h1>
        {data && <p className="text-muted">{glance(data)}</p>}
      </header>
      {notice && (
        <p role="alert" className="text-sm text-alert">
          {notice}
        </p>
      )}
      {state !== 'ready' && <LoadGate state={state} error={error} onRetry={reload} />}
      {state !== 'unpaired' && data && (
        <>
          {session ? (
            <section className="frame p-6">
              <FocusNow session={session} onChange={focus.setData} />
            </section>
          ) : (
            focus.data &&
            data.items.length > 0 && (
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-muted">
                <p>Press Focus on a task and what doesn’t belong to it goes out of the way.</p>
                <select
                  aria-label="How long"
                  value={minutes ?? ''}
                  onChange={(e) => setMinutes(e.target.value ? Number(e.target.value) : null)}
                  className={`${FIELD} text-text sm:w-auto`}
                >
                  <option value="">Until it’s done</option>
                  {LENGTHS.map((m) => (
                    <option key={m} value={m}>
                      {m} minutes
                    </option>
                  ))}
                </select>
                <label className="flex min-h-11 items-center gap-2 text-text">
                  <input
                    type="checkbox"
                    checked={hardcore}
                    onChange={(e) => setHardcore(e.target.checked)}
                    className="size-5 accent-arc"
                  />
                  Hardcore
                </label>
                {hardcore && (
                  <p className="basis-full text-sm">
                    You can’t end it. It’s over when the time is up, or when THEA agrees that the
                    task is done. Without a length it takes the task’s own guess, or 50 minutes.
                  </p>
                )}
              </div>
            )
          )}
          {focus.data && !focus.data.browser && data.items.length > 0 && (
            <p className="text-sm text-muted">
              The browser on your PC isn’t connected, so tabs stay open. On its extensions page,
              turn on developer mode, choose Load unpacked and pick the folder apps/browser of THEA.
            </p>
          )}
          {refused && (
            <p role="alert" className="text-sm text-alert">
              {refused}
            </p>
          )}
          <AddTask today={data.today} />
          <div className="grid items-start gap-5 xl:grid-cols-2">
            {grouped(data.items).map((group) => (
              <Group key={group.title} title={group.title}>
                {rows(group.tasks, data.today)}
              </Group>
            ))}
            {data.resting.length > 0 && (
              <Group title="Back on another day">{rows(data.resting, data.today)}</Group>
            )}
            {data.done.length > 0 && (
              <Group title="Done today">{rows(data.done, data.today)}</Group>
            )}
          </div>
        </>
      )}
    </section>
  )
}

function glance({ items, done }: TaskList): string {
  const today = items.filter((t) => t.pressing).length
  if (today) return `${today} for today${done.length ? `, ${done.length} done` : ''}.`
  if (done.length) return `${done.length} done today, nothing left that has to be.`
  return items.length ? 'Nothing has to be done today.' : 'Add one below, or just tell her.'
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="frame flex flex-col gap-3 p-6">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  )
}

function AddTask({ today }: { today: string }) {
  const [title, setTitle] = useState('')
  const [when, setWhen] = useState<When>({ dueOn: null, repeats: null })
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
      setWhen({ dueOn: null, repeats: null })
      reloadAll()
    } catch (err) {
      setError(errorText(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-3">
      <div className="flex gap-3">
        <input
          aria-label="New task"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="What needs doing?"
          maxLength={200}
          className={FIELD}
        />
        <button type="submit" disabled={saving || !title.trim()} className={MAIN_BUTTON}>
          {saving ? 'Adding' : 'Add'}
        </button>
      </div>
      <WhenPicker value={when} today={today} onChange={setWhen} />
      {error && (
        <p role="alert" className="text-sm text-alert">
          {error}
        </p>
      )}
    </form>
  )
}

type When = { dueOn: string | null; repeats: string | null }

/** Whenever, by a day, or coming back on certain days. */
function WhenPicker({
  value,
  today,
  onChange,
}: {
  value: When
  today: string
  onChange: (value: When) => void
}) {
  const named = ['daily', 'weekdays', 'weekends']
  const certain = value.repeats !== null && !named.includes(value.repeats)
  const kind = value.repeats ? (certain ? 'days' : value.repeats) : value.dueOn ? 'due' : 'none'
  const days = certain ? (value.repeats ?? '').split(/,\s*/) : []
  return (
    <div className="flex flex-wrap items-center gap-2">
      <select
        aria-label="When"
        value={kind}
        onChange={(e) => {
          const to = e.target.value
          if (to === 'none') onChange({ dueOn: null, repeats: null })
          else if (to === 'due') onChange({ dueOn: today, repeats: null })
          else onChange({ dueOn: null, repeats: to === 'days' ? 'mon' : to })
        }}
        className={`${FIELD} sm:w-auto`}
      >
        <option value="none">Whenever</option>
        <option value="due">By a day</option>
        <option value="daily">Every day</option>
        <option value="weekdays">Weekdays</option>
        <option value="weekends">Weekends</option>
        <option value="days">Certain days</option>
      </select>
      {kind === 'due' && (
        <input
          type="date"
          aria-label="Due"
          required
          value={value.dueOn ?? ''}
          onChange={(e) => e.target.value && onChange({ dueOn: e.target.value, repeats: null })}
          className={`${FIELD} [color-scheme:dark] sm:w-auto`}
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
      <label className="flex min-h-11 items-center gap-3">
        <input
          type="checkbox"
          checked={important}
          onChange={(e) => setImportant(e.target.checked)}
          className="size-5 accent-arc"
        />
        Matters more than the rest
      </label>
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
