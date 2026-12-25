'use client'

import { useState } from 'react'

import { Switch } from '@/components/switch'
import { theaApi } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { errorText, useLoaded } from '@/lib/use-loaded'

/** Whether she speaks up by herself about what's happening on the PC. */
export function RemarksToggle() {
  const { data, setData, state, error } = useLoaded(theaApi.remarks)
  const [failed, setFailed] = useState('')

  async function flip(on: boolean) {
    const before = data
    setFailed('')
    setData({ on })
    try {
      await theaApi.setRemarks(on)
      play(on ? 'confirm' : 'dismiss')
    } catch (err) {
      setData(before)
      setFailed(errorText(err))
    }
  }

  if (state === 'unpaired') return null
  return (
    <div className="flex items-center justify-between gap-6 frame px-5 py-4">
      <div className="flex flex-col gap-1">
        <span id="remarks-label" className="font-semibold">
          Speaks up by herself
        </span>
        <span
          aria-live="polite"
          className={`text-sm ${failed || state === 'error' ? 'text-alert' : 'text-muted'}`}
        >
          {failed ||
            (state === 'error' && error) ||
            'She sees which window you’re in on your PC and now and then says something about it.'}
        </span>
      </div>
      <Switch
        on={data?.on ?? false}
        labelledBy="remarks-label"
        disabled={!data}
        onToggle={() => data && void flip(!data.on)}
      />
    </div>
  )
}
