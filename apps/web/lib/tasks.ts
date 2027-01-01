import type { FocusSession, Task, TaskList } from './api-client.ts'
import { addDays } from './calendar.ts'
import { formatDay, localDay } from './dates.ts'

const DAY_MS = 86_400_000

const REPEATS: Record<string, string> = {
  daily: 'Every day',
  weekdays: 'Weekdays',
  weekends: 'Weekends',
}

/** When it's for: "Today", "2 days late", "Sat 9 Jan", "Weekdays". Empty for whenever. */
export function whenText(task: Pick<Task, 'dueOn' | 'repeats'>, today: string): string {
  if (task.repeats) return REPEATS[task.repeats] ?? `Every ${task.repeats}`
  if (!task.dueOn) return ''
  // Rounded: a day is 23 or 25 hours when the clocks change.
  const days = Math.round((localDay(task.dueOn).getTime() - localDay(today).getTime()) / DAY_MS)
  if (days < 0) return days === -1 ? '1 day late' : `${-days} days late`
  if (days === 0) return 'Today'
  if (days === 1) return 'Tomorrow'
  return formatDay(task.dueOn, { weekday: 'short', day: 'numeric', month: 'short' })
}

/** Today's, and everything kept for later under a heading each, in the order they came. */
export function split({ items, resting }: TaskList): {
  today: Task[]
  later: { title: string; tasks: Task[] }[]
} {
  const waiting = items.filter((t) => !t.pressing)
  return {
    today: items.filter((t) => t.pressing),
    later: [
      { title: 'On a day', tasks: waiting.filter((t) => t.dueOn) },
      { title: 'No day yet', tasks: waiting.filter((t) => !t.dueOn) },
      { title: 'Comes back by itself', tasks: resting },
    ].filter((g) => g.tasks.length > 0),
  }
}

export type When = Pick<Task, 'dueOn' | 'repeats'>

/** When a task can be for, the usual first. */
export const WHEN = [
  { value: 'today', label: 'Today' },
  { value: 'daily', label: 'Every day' },
  { value: 'tomorrow', label: 'Tomorrow' },
  { value: 'day', label: 'On a day' },
  { value: 'weekdays', label: 'Weekdays' },
  { value: 'weekends', label: 'Weekends' },
  { value: 'days', label: 'Certain days' },
  { value: 'none', label: 'Some day' },
] as const
export type WhenKind = (typeof WHEN)[number]['value']

export function whenFor(kind: WhenKind, today: string): When {
  if (kind === 'none') return { dueOn: null, repeats: null }
  if (kind === 'today') return { dueOn: today, repeats: null }
  if (kind === 'tomorrow' || kind === 'day') return { dueOn: addDays(today, 1), repeats: null }
  return { dueOn: null, repeats: kind === 'days' ? 'mon' : kind }
}

export function kindOf({ dueOn, repeats }: When, today: string): WhenKind {
  if (repeats) return repeats in REPEATS ? (repeats as WhenKind) : 'days'
  if (!dueOn) return 'none'
  if (dueOn === today) return 'today'
  return dueOn === addDays(today, 1) ? 'tomorrow' : 'day'
}

/** How long a session can be from the page, in minutes. */
export const LENGTHS = [25, 50, 90]
const SHORTEST = 5

/** What to start for one more task: with those already on, and the time that's left. */
export function focusWith(
  session: FocusSession | null,
  taskId: number,
  minutes: number | null,
  now: Date,
): { taskIds: number[]; minutes: number | null } {
  if (!session) return { taskIds: [taskId], minutes }
  const left = session.until && minutesUntil(session.until, now)
  return {
    taskIds: [...session.tasks.map((t) => t.id), taskId],
    minutes: left === null || left === '' ? null : Math.max(SHORTEST, left),
  }
}

export function minutesUntil(at: string, now: Date): number {
  return Math.max(0, Math.round((new Date(at).getTime() - now.getTime()) / 60_000))
}

/** "18 min left", or "12 min in" when it has no end. */
export function sessionTime(session: Pick<FocusSession, 'startedAt' | 'until'>, now: Date): string {
  if (session.until) return `${minutesUntil(session.until, now)} min left`
  return `${Math.max(0, Math.floor((now.getTime() - new Date(session.startedAt).getTime()) / 60_000))} min in`
}
