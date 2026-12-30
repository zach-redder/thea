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
  const [checking, setChecking] = useState(false)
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
        <h2 className="text-lg font-semibold">{session.hardcore ? 'Locked in' : 'In focus'}</h2>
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
                setChecking(session.hardcore)
                try {
                  await theaApi.settleTask(t.id, 'done')
                } finally {
                  setChecking(false)
                }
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
          disabled={session.locked}
          onClick={() => void run(theaApi.endFocus)}
          className={`${BUTTON} text-muted disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:text-muted`}
        >
          End session
        </button>
      </div>
      {session.hardcore && (
        <p className="text-sm text-muted">
          {session.freeFor
            ? `${session.freeFor} is on your calendar, so you can end it.`
            : 'It ends when the time is up, or when you check the tasks off and THEA agrees they’re done.'}
        </p>
      )}
      <p role="status" className="text-sm text-muted empty:hidden">
        {checking && 'Looking at what you did…'}
      </p>
      <p role="status" className="text-sm text-alert empty:hidden">
        {notice}
      </p>
    </div>
  )
}
