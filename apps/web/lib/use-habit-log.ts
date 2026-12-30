'use client'

import { useRef, useState } from 'react'

import { theaApi, type Habit, type HabitStatus } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { errorText } from '@/lib/use-loaded'

/** Checking habits off: shown at once, corrected by the answer, undone if it fails. */
export function useHabitLog(replace: (habit: Habit) => void) {
  const [notice, setNotice] = useState('')
  const [celebrating, setCelebrating] = useState<number | null>(null)
  const pending = useRef(new Set<number>())

  async function log(habit: Habit, status: HabitStatus | null, day?: string) {
    if (pending.current.has(habit.id)) return // a second tap before the first is saved
    pending.current.add(habit.id)
    setNotice('')
    const today = habit.recent.at(-1)?.day
    const on = day ?? today
    replace({
      ...habit,
      today: on === today ? status : habit.today,
      recent: habit.recent.map((d) => (d.day === on ? { ...d, status } : d)),
    })
    try {
      const saved = await theaApi.logHabit(habit.id, status ?? 'clear', day)
      replace(saved)
      const record = status === 'done' && saved.best > habit.best && saved.best > 2
      play(record ? 'triumph' : status === 'done' ? 'confirm' : 'dismiss')
      if (record) {
        setCelebrating(habit.id)
        window.setTimeout(() => setCelebrating(null), 900)
      }
    } catch (err) {
      replace(habit)
      setNotice(`${habit.name} wasn’t saved. ${errorText(err)}`)
    } finally {
      pending.current.delete(habit.id)
    }
  }

  return { log, notice, celebrating }
}
