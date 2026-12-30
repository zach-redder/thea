import type { FocusSession, Task } from './api-client.ts'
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

/** The open ones under a heading each, in the order they came. */
export function grouped(tasks: Task[]): { title: string; tasks: Task[] }[] {
  return [
    { title: 'For today', tasks: tasks.filter((t) => t.pressing) },
    { title: 'Coming up', tasks: tasks.filter((t) => !t.pressing && t.dueOn) },
    { title: 'Whenever', tasks: tasks.filter((t) => !t.pressing && !t.dueOn) },
  ].filter((g) => g.tasks.length > 0)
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
