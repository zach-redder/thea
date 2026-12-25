'use client'

import { useEffect, useState } from 'react'

import { Switch } from '@/components/switch'
import { type RoomListening, theaApi } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { useApiToken } from '@/lib/use-api-token'
import { errorText, useLoaded } from '@/lib/use-loaded'

const REFRESH_MS = 3000

function hint({ on, room, listening, problem }: RoomListening): string {
  if (problem) return problem
  if (!room) return 'No computer is set up as a room yet. Set VOICE_ROOM in its .env file.'
  if (!on) return `The ${room} microphone is off.`
  return listening
    ? `Listening in the ${room}. Only what follows “Hey THEA” leaves that computer.`
    : `Turning on the ${room} microphone.`
}

/** "Hey THEA" on or off, for every room microphone at once. */
export function ListeningToggle() {
  const token = useApiToken()
  const { data, setData, error, state, reload } = useLoaded(theaApi.listening, token ?? '')
  const [failed, setFailed] = useState('')

  useEffect(() => {
    if (!token) return
    const timer = setInterval(() => document.visibilityState === 'visible' && reload(), REFRESH_MS)
    return () => clearInterval(timer)
  }, [token, reload])

  if (!token) return null

  async function toggle() {
    if (!data) return
    const on = !data.on
    setFailed('')
    setData({ ...data, on, listening: false })
    try {
      await theaApi.setListening(on)
      play(on ? 'confirm' : 'dismiss')
    } catch (err) {
      setData(data)
      setFailed(errorText(err))
    }
  }

  return (
    <div className="flex items-center justify-between gap-6 frame px-5 py-4">
      <div className="flex flex-col gap-1">
        <span id="listening-label" className="font-semibold">
          Listen for “Hey THEA”
        </span>
        <span
          aria-live="polite"
          className={`text-sm ${failed || data?.problem || state === 'error' ? 'text-alert' : 'text-muted'}`}
        >
          {failed || (data ? hint(data) : error || 'Checking the microphone.')}
        </span>
      </div>
      <Switch
        on={data?.on ?? false}
        labelledBy="listening-label"
        disabled={!data}
        onToggle={() => void toggle()}
      />
    </div>
  )
}
