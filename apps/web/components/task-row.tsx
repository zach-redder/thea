import type { ReactNode } from 'react'

import type { Task, TaskState } from '@/lib/api-client'
import { whenText } from '@/lib/tasks'

/** One task with a box to check. `onOpen` makes the words a button for more. */
export function TaskRow({
  task,
  today,
  onSettle,
  onOpen,
  open = false,
  action,
  children,
}: {
  task: Task
  /** Empty: when it's for doesn't matter here. */
  today: string
  onSettle: (task: Task, state: TaskState) => void
  onOpen?: () => void
  open?: boolean
  /** At the end of the row. */
  action?: ReactNode
  children?: ReactNode
}) {
  const done = task.state === 'done'
  const about = [
    task.minutes && `about ${task.minutes} min`,
    task.project,
    task.source !== 'zach' && task.source !== 'thea' && `from ${task.source}`,
  ].filter(Boolean)
  const when = today && whenText(task, today)
  const words = (
    <>
      <span className={`break-words ${done ? 'text-muted line-through decoration-line' : ''}`}>
        {task.title}
      </span>
      {task.important && !done && (
        <span className="ml-2 rounded-full border border-arc/40 bg-arc/10 px-2 py-0.5 text-xs text-glint">
          Important
        </span>
      )}
      {!done && (when || about.length > 0) && (
        <span className="block text-xs text-muted">
          {when && <span className={task.late ? 'text-alert' : undefined}>{when}</span>}
          {when && about.length > 0 && ', '}
          {about.join(', ')}
        </span>
      )}
    </>
  )
  return (
    <li className="flex flex-col">
      <div className="flex items-center gap-3">
        <button
          type="button"
          role="checkbox"
          aria-checked={done}
          aria-label={task.title}
          onClick={() => onSettle(task, done ? 'open' : 'done')}
          className="group grid size-11 shrink-0 place-items-center rounded-full transition-transform duration-150 focus-visible:outline-2 focus-visible:outline-arc active:scale-90"
        >
          <span
            className={`grid size-6 place-items-center rounded-lg border-2 transition-colors duration-300 ${
              done
                ? 'border-arc bg-arc text-ink'
                : 'border-arc/50 group-hover:border-arc group-hover:bg-arc/30'
            }`}
          >
            {done && (
              <svg viewBox="0 0 24 24" aria-hidden className="size-4 fill-none stroke-current">
                <path d="M5 12.5l4.5 4.5L19 7.5" strokeWidth="3" strokeLinecap="round" />
              </svg>
            )}
          </span>
        </button>
        {onOpen ? (
          <button
            type="button"
            aria-expanded={open}
            onClick={onOpen}
            className="min-h-11 min-w-0 flex-1 rounded-lg py-1 text-left transition-colors hover:text-glint focus-visible:outline-2 focus-visible:outline-arc"
          >
            {words}
          </button>
        ) : (
          <div className="min-w-0 flex-1 py-1">{words}</div>
        )}
        {action}
      </div>
      {children}
    </li>
  )
}
