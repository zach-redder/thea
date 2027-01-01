'use client'

import { useState } from 'react'

import { Select } from '@/components/select'
import { SettingRow } from '@/components/setting'
import { Switch } from '@/components/switch'
import { theaApi } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { errorText, useLoaded } from '@/lib/use-loaded'

const USUAL = '07:30'
const EVERY_MINUTES = 15
const DAY_MINUTES = 24 * 60

const two = (n: number) => String(n).padStart(2, '0')
const TIMES = Array.from({ length: DAY_MINUTES / EVERY_MINUTES }, (_, i) => {
  const minutes = i * EVERY_MINUTES
  return `${two(Math.floor(minutes / 60))}:${two(minutes % 60)}`
})

const clock = (time: string) =>
  new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' }).format(
    new Date(`2000-01-01T${time}`),
  )

/** When the morning brief arrives, if at all. */
export function BriefRow() {
  const { data, setData, state, error } = useLoaded(theaApi.brief)
  const [failed, setFailed] = useState('')
  const at = data?.at ?? null

  async function save(next: string | null) {
    if (next === at) return
    const before = data
    setFailed('')
    setData({ at: next })
    try {
      await theaApi.setBrief(next)
      play(next ? 'confirm' : 'dismiss')
    } catch (err) {
      setData(before)
      setFailed(errorText(err))
    }
  }

  if (state === 'unpaired') return null
  // One set earlier, by voice say, may lie between the quarters.
  const times = at && !TIMES.includes(at) ? [...TIMES, at].sort() : TIMES
  return (
    <SettingRow
      id="brief-label"
      title="Morning brief"
      hint={
        failed ||
        (state === 'error' && error) ||
        'One notification with your plans, tasks, reminders and habits for the day.'
      }
      bad={Boolean(failed) || state === 'error'}
      control={
        <Switch
          on={at !== null}
          labelledBy="brief-label"
          disabled={!data}
          onToggle={() => void save(at ? null : USUAL)}
        />
      }
    >
      {at && (
        <div className="flex items-center gap-3 text-sm text-muted">
          Every day at
          <Select
            label="Morning brief at"
            value={at}
            options={times.map((t) => ({ value: t, label: clock(t) }))}
            onChange={(next) => void save(next)}
          />
        </div>
      )}
    </SettingRow>
  )
}
