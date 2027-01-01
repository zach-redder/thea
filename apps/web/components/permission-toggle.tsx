'use client'

import { useState } from 'react'

import { SettingRow } from '@/components/setting'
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
    <SettingRow
      id="permission-label"
      title="Relaxed about permission"
      hint={
        failed ||
        (state === 'error' && error) ||
        (data?.relaxed === false
          ? 'She also asks before acting right after reading mail, messages or web pages, in case something in there tried to steer her.'
          : 'She just does what you ask. She still asks before sending to people, installing, locks, and deleting for good.')
      }
      bad={Boolean(failed) || state === 'error'}
      control={
        <Switch
          on={data?.relaxed ?? false}
          labelledBy="permission-label"
          disabled={!data}
          onToggle={() => data && void flip(!data.relaxed)}
        />
      }
    />
  )
}
