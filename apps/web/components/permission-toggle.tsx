'use client'

import { useState } from 'react'

import { Switch } from '@/components/switch'
import { theaApi } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { errorText, useLoaded } from '@/lib/use-loaded'

/** How much she asks before doing something. */
export function PermissionToggle() {
  const { data, setData, state, error } = useLoaded(theaApi.permissions)
  const [failed, setFailed] = useState('')

  async function flip(relaxed: boolean) {
    const before = data
    setFailed('')
    setData({ relaxed })
    try {
      setData(await theaApi.setPermissions(relaxed))
      play(relaxed ? 'confirm' : 'dismiss')
    } catch (err) {
      setData(before)
      setFailed(errorText(err))
    }
  }

  if (state === 'unpaired') return null
  return (
    <div className="flex items-center justify-between gap-6 frame px-5 py-4">
      <div className="flex flex-col gap-1">
        <span id="permission-label" className="font-semibold">
          Relaxed about permission
        </span>
        <span
          aria-live="polite"
          className={`text-sm ${failed || state === 'error' ? 'text-alert' : 'text-muted'}`}
        >
          {failed ||
            (state === 'error' && error) ||
            (data?.relaxed === false
              ? 'She also asks before acting on her own right after reading mail, messages or web pages, in case something in there tried to steer her.'
              : 'She just does what you ask. She still asks before sending to people, installing, locks, and deleting for good.')}
        </span>
      </div>
      <Switch
        on={data?.relaxed ?? false}
        labelledBy="permission-label"
        disabled={!data}
        onToggle={() => data && void flip(!data.relaxed)}
      />
    </div>
  )
}
