'use client'

import { useEffect, useState } from 'react'

import { SettingRow } from '@/components/setting'
import { Switch } from '@/components/switch'
import { type EyesState, theaApi } from '@/lib/api-client'
import { formatTime } from '@/lib/dates'
import { play } from '@/lib/sound'
import { useApiToken } from '@/lib/use-api-token'
import { knowEyes, useEyes } from '@/lib/use-eyes'
import { errorText, useLoaded } from '@/lib/use-loaded'

const REFRESH_MS = 5000

function hint({ on, watching, problem, present, company }: EyesState): string {
  if (!on)
    return 'The camera is off. Switched on, she notices when you come in, what you’re wearing or carrying, and how you seem.'
  if (problem) return problem
  if (!watching)
    return 'Closed for now: she’s private, asleep or off, or your hands have the camera.'
  if (company) return 'Someone else is there, so no picture leaves this computer.'
  return present ? 'Watching. She sees you.' : 'Watching. Nobody’s in view.'
}

/** The camera in the room: its switch, what happens with pictures, and what she wrote down. */
export function EyesRow() {
  const token = useApiToken()
  const { data, setData, error, state, reload } = useLoaded(theaApi.eyes, token ?? '')
  const live = useEyes()
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')

  useEffect(() => reload(), [live, reload])
  useEffect(() => {
    if (!token) return
    const timer = setInterval(() => document.visibilityState === 'visible' && reload(), REFRESH_MS)
    return () => clearInterval(timer)
  }, [token, reload])

  if (!token) return null

  async function attempt(work: () => Promise<void>) {
    setBusy(true)
    setFailed('')
    try {
      await work()
    } catch (err) {
      setFailed(errorText(err))
    } finally {
      setBusy(false)
    }
  }
  const toggle = () =>
    attempt(async () => {
      const next = await theaApi.setEyes(!data?.on)
      setData(next)
      knowEyes(next)
      play(next.on ? 'confirm' : 'dismiss')
    })
  const forget = () =>
    attempt(async () => {
      await theaApi.forgetSeen()
      play('remove')
      reload()
    })

  const wrong = failed || (state === 'error' && error) || (data?.on && data.problem)
  return (
    <SettingRow
      id="eyes-label"
      title="See me in the room"
      hint={failed || (data ? hint(data) : error || 'Checking the camera.')}
      bad={Boolean(wrong)}
      control={
        <Switch
          on={data?.on ?? false}
          labelledBy="eyes-label"
          disabled={!data || busy}
          onToggle={() => void toggle()}
        />
      }
    >
      <details className="text-sm text-muted">
        <summary className="flex min-h-11 w-fit cursor-pointer items-center font-semibold hover:text-text focus-visible:outline-2 focus-visible:outline-arc">
          What happens with the pictures
        </summary>
        <p className="pb-1">
          This computer watches the webcam itself. Only when something changes does one picture of
          you go to Claude, at most 40 a day plus the times you ask. While it notices someone else,
          none do; a person barely in the picture can be missed. No picture is kept, just a few
          words for a day. You can also say “close your eyes”.
        </p>
      </details>
      {data && data.seen.length > 0 && (
        <>
          <ul className="flex max-h-56 flex-col gap-1.5 overflow-y-auto text-sm">
            {data.seen.map((s) => (
              <li key={s.at} className="flex gap-3">
                <time dateTime={s.at} className="shrink-0 text-muted tabular-nums">
                  {formatTime(s.at)}
                </time>
                <span>{s.text}</span>
              </li>
            ))}
          </ul>
          <button
            type="button"
            disabled={busy}
            onClick={() => void forget()}
            className="min-h-11 self-start text-sm font-semibold text-muted hover:text-alert focus-visible:outline-2 focus-visible:outline-arc disabled:opacity-40"
          >
            Forget what she saw
          </button>
        </>
      )}
    </SettingRow>
  )
}
