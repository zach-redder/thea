'use client'

import { useState, type Dispatch, type SetStateAction } from 'react'

import { theaApi, type Task, type TaskList, type TaskState } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { errorText, reloadAll } from '@/lib/use-loaded'

/** Checking tasks off, putting them back and removing them: shown at once, put right if it fails. */
export function useTasks(setData: Dispatch<SetStateAction<TaskList | null>>) {
  const [notice, setNotice] = useState('')

  async function settle(task: Task, state: TaskState) {
    setNotice('')
    setData((prev) => {
      if (!prev) return prev
      const without = (tasks: Task[]) => tasks.filter((t) => t.id !== task.id)
      return {
        ...prev,
        items: state === 'open' ? [...prev.items, { ...task, state }] : without(prev.items),
        resting: without(prev.resting),
        done: state === 'done' ? [...prev.done, { ...task, state }] : without(prev.done),
      }
    })
    try {
      await theaApi.settleTask(task.id, state)
      play(state === 'done' ? 'confirm' : state === 'open' ? 'dismiss' : 'remove')
    } catch (err) {
      setNotice(`${task.title} wasn’t saved. ${errorText(err)}`)
    }
    reloadAll() // the order, and whatever else shows it
  }

  return { settle, notice }
}
