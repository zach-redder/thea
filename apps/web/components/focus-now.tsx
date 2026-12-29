'use client'

import { useEffect, useState } from 'react'

import { TaskRow } from '@/components/task-row'
import { theaApi, type Focus, type FocusSession } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { sessionTime } from '@/lib/tasks'
import { errorText, reloadAll } from '@/lib/use-loaded'

const BUTTON =
  'min-h-11 text-sm font-semibold transition-colors hover:text-glint focus-visible:outline-2 focus-visible:outline-arc'

/** The focus session that's on: its tasks, how long, and what was put away last. */
export function FocusNow({
  session,
  onChange,
}: {
  session: FocusSession
  onChange: (focus: Focus) => void
}) {
  const [now, setNow] = useState(() => new Date())
  const [notice, setNotice] = useState('')
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 15_000)
    return () => clearInterval(timer)
  }, [])

  async function run(what: () => Promise<Focus>) {
    setNotice('')
    try {
      onChange(await what())
      play('confirm')
    } catch (err) {
      setNotice(errorText(err))
    }
  }

  const last = session.keptOut[0]
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-lg font-semibold">In focus</h2>
        <span className="text-sm text-glint tabular-nums">{sessionTime(session, now)}</span>
      </div>
      <ul className="flex flex-col gap-1">
        {session.tasks.map((t) => (
          <TaskRow
            key={t.id}
            task={t}
            today=""
            onSettle={() =>
              void run(async () => {
                await theaApi.settleTask(t.id, 'done')
                reloadAll()
                return theaApi.focus()
              })
            }
          />
        ))}
      </ul>
      {last && (
        <p className="text-sm break-words text-muted">
          Put away: <span className="text-text">{last.title}</span>
          {session.keptOut.length > 1 && `, and ${session.keptOut.length - 1} before it`}
        </p>
      )}
      <div className="flex flex-wrap gap-x-6">
        {last && (
          <button
            type="button"
            onClick={() => void run(theaApi.allowFocus)}
            className={`${BUTTON} text-arc`}
          >
            That was fine
          </button>
        )}
        <button
          type="button"
          onClick={() => void run(theaApi.endFocus)}
          className={`${BUTTON} text-muted`}
        >
          End session
        </button>
      </div>
      <p role="status" className="text-sm text-alert empty:hidden">
        {notice}
      </p>
    </div>
  )
}
