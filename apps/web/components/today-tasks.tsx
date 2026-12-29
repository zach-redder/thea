'use client'

import Link from 'next/link'
import { useState } from 'react'

import { TaskRow } from '@/components/task-row'
import { theaApi, type Task } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { errorText } from '@/lib/use-loaded'

/** What's due today, to check off. The whole list is a page of its own. */
export function TodayTasks({
  tasks,
  today,
  onChange,
}: {
  tasks: Task[]
  today: string
  onChange: (change: (current: Task[]) => Task[]) => void
}) {
  const [notice, setNotice] = useState('')

  async function finish(task: Task) {
    setNotice('')
    onChange((current) => current.filter((t) => t.id !== task.id))
    try {
      await theaApi.settleTask(task.id, 'done')
      play('confirm')
    } catch (err) {
      onChange((current) => [...current, task])
      setNotice(`${task.title} wasn’t saved. ${errorText(err)}`)
    }
  }

  return (
    <section aria-labelledby="tasks" className="frame flex flex-col gap-3 p-6">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="tasks" className="text-lg font-semibold">
          Tasks
        </h2>
        <Link
          href="/tasks"
          className="text-sm font-semibold text-arc underline-offset-4 hover:underline"
        >
          All tasks
        </Link>
      </div>
      {notice && (
        <p role="alert" className="text-sm text-alert">
          {notice}
        </p>
      )}
      {tasks.length === 0 ? (
        <p className="text-muted">Nothing due today.</p>
      ) : (
        <ul className="flex flex-col gap-1">
          {tasks.map((t) => (
            <TaskRow key={t.id} task={t} today={today} onSettle={() => void finish(t)} />
          ))}
        </ul>
      )}
    </section>
  )
}
