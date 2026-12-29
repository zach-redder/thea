import type { Task } from './api-client.ts'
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
