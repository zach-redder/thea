'use client'

import { useState } from 'react'

import { ApiError, apiToken, theaApi } from '@/lib/api-client'
import { useApiToken } from '@/lib/use-api-token'

type Status = 'idle' | 'saved' | 'checking' | 'invalid' | 'unreachable'

const MESSAGES: Record<Status, string> = {
  idle: '',
  saved: 'Paired. THEA will recognise this device from now on.',
  checking: 'Checking…',
  invalid: 'That token was rejected. Copy THEA_API_TOKEN from the server’s .env and try again.',
  unreachable: 'Couldn’t reach THEA. Is the agent running?',
}

/** Pairing: paste THEA_API_TOKEN once per device. It's checked against the agent, then kept in localStorage. */
export function PairingCard() {
  const stored = useApiToken()
  const [status, setStatus] = useState<Status>('idle')
  const [token, setToken] = useState('')

  async function save(event: React.FormEvent) {
    event.preventDefault()
    if (!token.trim()) return
    setStatus('checking')
    try {
      if (await theaApi.verifyToken(token)) {
        apiToken.set(token)
        setToken('')
        setStatus('saved')
      } else {
        setStatus('invalid')
      }
    } catch (err) {
      setStatus(err instanceof ApiError ? 'invalid' : 'unreachable')
    }
  }

  function unpair() {
    apiToken.clear()
    setStatus('idle')
  }

  const good = Boolean(stored)
  return (
    <section
      className="flex max-w-xl flex-col gap-4 rounded-[var(--radius-card)] border border-line bg-panel p-6"
      aria-labelledby="pairing"
    >
      <div className="flex items-center justify-between gap-4">
        <h2 id="pairing" className="text-lg font-semibold">
          Device pairing
        </h2>
        <span
          className={`rounded-full px-3 py-1 text-xs font-semibold ${good ? 'bg-tide/15 text-tide' : 'bg-line text-muted'}`}
        >
          {good ? 'Paired' : 'Not paired'}
        </span>
      </div>
      <form onSubmit={save} className="flex flex-col gap-3 sm:flex-row">
        <label htmlFor="token" className="sr-only">
          THEA API token
        </label>
        <input
          id="token"
          type="password"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          placeholder={good ? 'Paste a new token to replace it' : 'Paste THEA_API_TOKEN'}
          autoComplete="off"
          className="min-h-12 flex-1 rounded-full border border-line bg-ink px-5 font-mono text-sm text-text placeholder:font-sans placeholder:text-muted focus-visible:border-ember focus-visible:outline-none"
        />
        <button
          type="submit"
          disabled={status === 'checking' || !token.trim()}
          className="min-h-12 rounded-full bg-ember px-6 font-semibold text-ink transition-opacity hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ember disabled:opacity-50"
        >
          Pair
        </button>
      </form>
      <div className="flex items-center justify-between gap-4 text-sm">
        <p
          role="status"
          className={status === 'invalid' || status === 'unreachable' ? 'text-alert' : 'text-muted'}
        >
          {MESSAGES[status]}
        </p>
        {good && (
          <button
            type="button"
            onClick={unpair}
            className="text-muted underline-offset-4 hover:text-text hover:underline"
          >
            Unpair
          </button>
        )}
      </div>
    </section>
  )
}
