'use client'

import { useEffect, useState } from 'react'

import { Switch } from '@/components/switch'
import { type Mode, type RoomListening, theaApi } from '@/lib/api-client'
import { useConversation } from '@/lib/conversation'
import { needsName } from '@/lib/ears'
import { play } from '@/lib/sound'
import { useApiToken } from '@/lib/use-api-token'
import { errorText, useLoaded } from '@/lib/use-loaded'

const REFRESH_MS = 3000

function hint(now: RoomListening, her: Mode | null): string {
  const { on, room, listening, problem } = now
  if (on && her === 'off') return 'She’s off, so the microphone is closed. Switch her on to use it.'
  if (problem) return problem
  if (!room) return 'No computer is set up as a room yet. Set VOICE_ROOM in its .env file.'
  if (!on) return `The ${room} microphone is off.`
  const why = needsName(now)
  if (why) return `Listening in the ${room}. ${why}.`
  return listening
    ? `Listening in the ${room}. Just talk; anyone else says “Hey THEA”. Sound never leaves that computer.`
    : `Turning on the ${room} microphone.`
}

/** Every room microphone at once, on or off. */
export function ListeningToggle() {
  const token = useApiToken()
  const { data, setData, error, state, reload } = useLoaded(theaApi.listening, token ?? '')
  const [failed, setFailed] = useState('')
  const { her } = useConversation()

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
          Listen in the room
        </span>
        <span
          aria-live="polite"
          className={`text-sm ${failed || data?.problem || state === 'error' ? 'text-alert' : 'text-muted'}`}
        >
          {failed || (data ? hint(data, her) : error || 'Checking the microphone.')}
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
