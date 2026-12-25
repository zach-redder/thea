'use client'

import { useState } from 'react'

import { Switch } from '@/components/switch'
import { theaApi } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { errorText, useLoaded } from '@/lib/use-loaded'

const USUAL = '07:30'

/** When the morning brief arrives, if at all. */
export function BriefCard() {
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
  return (
    <div className="flex flex-col gap-3 frame px-5 py-4">
      <div className="flex items-center justify-between gap-6">
        <div className="flex flex-col gap-1">
          <span id="brief-label" className="font-semibold">
            Morning brief
          </span>
          <span
            aria-live="polite"
            className={`text-sm ${failed || state === 'error' ? 'text-alert' : 'text-muted'}`}
          >
            {failed ||
              (state === 'error' && error) ||
              'One notification with your plans, reminders and habits for the day.'}
          </span>
        </div>
        <Switch
          on={at !== null}
          labelledBy="brief-label"
          disabled={!data}
          onToggle={() => void save(at ? null : USUAL)}
        />
      </div>
      {at && (
        <label className="flex items-center gap-3 text-sm text-muted">
          Every day at
          <input
            key={at}
            type="time"
            defaultValue={at}
            onBlur={(e) => e.target.value && void save(e.target.value)}
            className="min-h-11 rounded-full border border-line bg-ink px-4 text-text tabular-nums focus:border-arc focus:outline-none"
          />
        </label>
      )}
    </div>
  )
}
