'use client'

import { useEffect, useState } from 'react'

import { ApiError, type Integration, theaApi } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { useApiToken } from '@/lib/use-api-token'

// Only accounts THEA can use today; the rest of thea.integrations appears here as each one is built.
const ACCOUNTS = [
  {
    name: 'google_calendar',
    label: 'Google Calendar',
    about: 'Knows your schedule. Adds events after you approve them.',
    setup: 'Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to the server’s .env, then restart it.',
  },
  {
    name: 'github',
    label: 'GitHub',
    about: 'Watches your pull requests, builds and reviews.',
    setup: 'Add GITHUB_TOKEN to the server’s .env, then restart it.',
  },
]

const GOOGLE_SIGN_IN = 'https://accounts.google.com/'
const NEXT_CONVERSATION =
  'Google Calendar is connected. It’s available from your next conversation.'

function messageFrom(err: unknown): string {
  return err instanceof ApiError ? err.message : 'Couldn’t reach THEA. Is the agent running?'
}

export function ConnectedAccounts() {
  const token = useApiToken()
  const [accounts, setAccounts] = useState<Integration[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<{ text: string; bad: boolean } | null>(null)

  useEffect(() => {
    if (!token) return
    let current = true
    theaApi
      .integrations()
      .then((r) => {
        if (current) setAccounts(r.items ?? [])
      })
      .catch((err: unknown) => {
        if (!current) return
        setAccounts([])
        setNote({ text: messageFrom(err), bad: true })
      })
    return () => {
      current = false
    }
  }, [token])

  if (!token) return null

  async function connect() {
    setBusy(true)
    setNote(null)
    try {
      const { authorizeUrl } = await theaApi.connectGoogle()
      if (!authorizeUrl.startsWith(GOOGLE_SIGN_IN)) throw new Error('unexpected sign-in address')
      window.location.assign(authorizeUrl)
    } catch (err) {
      setNote({ text: messageFrom(err), bad: true })
      setBusy(false)
    }
  }

  async function disconnect() {
    setBusy(true)
    setNote(null)
    try {
      const { revoked } = await theaApi.disconnectGoogle()
      setAccounts(
        (all) =>
          all?.map((a) =>
            a.name === 'google_calendar' ? { ...a, status: 'not_configured' } : a,
          ) ?? null,
      )
      setNote({
        text: revoked
          ? 'Google Calendar is disconnected.'
          : 'Disconnected here, but Google didn’t confirm. Remove THEA’s access in your Google account too.',
        bad: !revoked,
      })
    } catch (err) {
      setNote({ text: messageFrom(err), bad: true })
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      className="flex max-w-xl flex-col gap-4 rounded-[var(--radius-card)] border border-line bg-panel p-6"
      aria-labelledby="accounts"
    >
      <h2 id="accounts" className="text-lg font-semibold">
        Connected accounts
      </h2>
      <ul className="flex flex-col divide-y divide-line" aria-busy={accounts === null}>
        {ACCOUNTS.map(({ name, label, about, setup }) => {
          const account = accounts?.find((a) => a.name === name)
          const connected = account?.status === 'connected'
          const expired = account?.status === 'expired'
          return (
            <li
              key={name}
              className="flex items-center justify-between gap-4 py-4 first:pt-0 last:pb-0"
            >
              <div className="flex min-w-0 flex-col gap-1">
                <span className="flex items-center gap-2 font-semibold">
                  <span
                    aria-hidden
                    className={`size-2 rounded-full transition-colors duration-500 ${
                      connected
                        ? 'bg-glint shadow-[0_0_10px_var(--color-arc)]'
                        : expired
                          ? 'bg-alert'
                          : 'bg-line'
                    }`}
                  />
                  {label}
                </span>
                <span className="text-sm text-muted">
                  {accounts === null
                    ? 'Checking…'
                    : expired
                      ? 'The sign-in expired. Connect it again.'
                      : connected || account?.canConnect
                        ? about
                        : account && !account.enabled
                          ? 'Switched off in THEA’s database.'
                          : setup}
                </span>
              </div>
              {name === 'google_calendar' && (connected || account?.canConnect) ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={connected ? disconnect : connect}
                  aria-label={`${connected ? 'Disconnect' : 'Connect'} ${label}`}
                  className={`min-h-11 shrink-0 rounded-full px-5 text-sm font-semibold transition-opacity focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-50 ${
                    connected
                      ? 'border border-line text-muted hover:text-text'
                      : 'bg-arc text-ink hover:opacity-90'
                  }`}
                >
                  {connected ? 'Disconnect' : 'Connect'}
                </button>
              ) : (
                connected && <span className="shrink-0 text-sm text-glint">Connected</span>
              )}
            </li>
          )
        })}
      </ul>
      <p
        role="status"
        className={`text-sm empty:hidden ${note?.bad ? 'text-alert' : 'text-muted'}`}
      >
        {note?.text}
      </p>
    </section>
  )
}

type Finish = { state: 'working' | 'done' | 'failed'; text: string }

// Module-level, so React's development double-mount can't spend the one-time code twice.
let finishing: Promise<Finish> | null = null

async function finishFromUrl(): Promise<Finish> {
  const params = new URLSearchParams(window.location.search)
  const state = params.get('state')
  const code = params.get('code')
  // The code is single-use, but it still doesn't belong in the address bar or history.
  window.history.replaceState(null, '', window.location.pathname)
  if (params.get('error')) return { state: 'failed', text: 'Google sign-in was cancelled.' }
  if (!state || !code)
    return { state: 'failed', text: 'There’s no sign-in to finish here. Start from Settings.' }
  try {
    await theaApi.finishGoogle(state, code)
    return { state: 'done', text: NEXT_CONVERSATION }
  } catch (err) {
    return { state: 'failed', text: messageFrom(err) }
  }
}

/** Where Google sends the browser back: hands the code to the agent, then says how it went. */
export function GoogleSignInResult() {
  const [result, setResult] = useState<Finish>({
    state: 'working',
    text: 'Finishing the Google sign-in…',
  })

  useEffect(() => {
    let current = true
    finishing ??= finishFromUrl()
    void finishing.then((r) => {
      if (!current) return
      finishing = null // a later sign-in in this tab starts fresh
      setResult(r)
      if (r.state === 'done') play('confirm')
    })
    return () => {
      current = false
    }
  }, [])

  return (
    <p role="status" className={result.state === 'failed' ? 'text-alert' : 'text-text'}>
      {result.text}
    </p>
  )
}
