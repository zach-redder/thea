'use client'

import { useEffect, useState } from 'react'

import { Switch } from '@/components/switch'
import { theaApi } from '@/lib/api-client'
import { pushState, turnOffPush, turnOnPush, type PushState } from '@/lib/push'
import { play } from '@/lib/sound'
import { useApiToken } from '@/lib/use-api-token'
import { errorText } from '@/lib/use-loaded'

const HINTS: Record<PushState, string> = {
  on: 'THEA can reach this device when she needs your OK.',
  off: 'Let THEA reach this device when she needs your OK.',
  blocked: 'Notifications are blocked. Allow them for THEA in your browser or phone settings.',
  'install-first':
    'Add THEA to your Home Screen first: tap Share, then Add to Home Screen, and open her from there.',
  unsupported: 'This browser can’t show notifications.',
  'not-set-up': 'The server has no notification keys yet. Add the VAPID keys to its .env file.',
}

// The browser's own refusals are DOMExceptions; everything else came from talking to THEA.
const problem = (err: unknown): string =>
  err instanceof DOMException
    ? 'This browser couldn’t turn notifications on. Check its notification settings, then try again.'
    : errorText(err)

export function PushToggle() {
  const token = useApiToken()
  const [state, setState] = useState<PushState | null>(null)
  const [busy, setBusy] = useState(false)
  const [turningOn, setTurningOn] = useState(false)
  const [message, setMessage] = useState<{ text: string; bad: boolean } | null>(null)

  useEffect(() => {
    if (!token) return
    let current = true
    pushState().then(
      (s) => current && setState(s),
      (err: unknown) => current && setMessage({ text: problem(err), bad: true }),
    )
    return () => {
      current = false
    }
  }, [token])

  async function act(work: () => Promise<void>) {
    setBusy(true)
    setMessage(null)
    try {
      await work()
    } catch (err) {
      setMessage({ text: problem(err), bad: true })
    } finally {
      setBusy(false)
    }
  }

  const toggle = () =>
    act(async () => {
      setTurningOn(state !== 'on') // the browser's first sign-up can take several seconds
      const next = await (state === 'on' ? turnOffPush() : turnOnPush()).finally(() =>
        setTurningOn(false),
      )
      setState(next)
      play(next === 'on' ? 'confirm' : 'dismiss')
    })

  const test = () =>
    act(async () => {
      const { sent } = await theaApi.pushTest()
      setMessage(
        sent > 0
          ? { text: `Sent to ${sent} ${sent === 1 ? 'device' : 'devices'}.`, bad: false }
          : { text: 'No device took it. Turn notifications off and on again.', bad: true },
      )
    })

  if (!token) return null
  return (
    <div className="flex flex-col gap-2 rounded-[var(--radius-card)] border border-line bg-panel px-5 py-4">
      <div className="flex items-center justify-between gap-6">
        <div className="flex flex-col gap-1">
          <span id="push-label" className="font-semibold">
            Notifications
          </span>
          <span className="text-sm text-muted" aria-live="polite">
            {turningOn ? 'Turning on. This can take a few seconds.' : HINTS[state ?? 'off']}
          </span>
        </div>
        <Switch
          on={state === 'on'}
          labelledBy="push-label"
          disabled={busy || (state !== 'on' && state !== 'off')}
          onToggle={() => void toggle()}
        />
      </div>
      {state === 'on' && (
        <button
          type="button"
          onClick={() => void test()}
          disabled={busy}
          className="min-h-11 self-start text-sm font-semibold text-arc hover:underline focus-visible:outline-2 focus-visible:outline-arc disabled:opacity-40"
        >
          Send a test
        </button>
      )}
      {message && (
        <p role="status" className={`text-sm ${message.bad ? 'text-alert' : 'text-muted'}`}>
          {message.text}
        </p>
      )}
    </div>
  )
}
