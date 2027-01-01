'use client'

import { useEffect, useState } from 'react'

import { Columns } from '@/components/columns'
import { type Account, ACCOUNT_GROUPS, accountLabel, PROVIDERS } from '@/lib/accounts'
import { ApiError, apiToken, type Integration, type Revocation, theaApi } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { useApiToken } from '@/lib/use-api-token'

function messageFrom(err: unknown): string {
  return err instanceof ApiError ? err.message : 'Couldn’t reach THEA. Is the agent running?'
}

function goodbye(label: string, revocation: Revocation): string {
  if (revocation === 'unconfirmed' || revocation === 'unsupported')
    return `${label} is disconnected here. To remove THEA’s permission completely, remove it in that account’s own settings too.`
  if (revocation === 'kept')
    return `${label} is disconnected. Google still lists THEA because your other Google accounts here use it.`
  return `${label} is disconnected.`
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

  async function connect(account: Account) {
    setBusy(true)
    setNote(null)
    try {
      const { authorizeUrl } = await theaApi.connectAccount(account.name)
      const expected = PROVIDERS[account.provider ?? '']?.signInUrl
      if (!expected || !authorizeUrl.startsWith(expected)) throw new Error('unexpected address')
      window.location.assign(authorizeUrl)
    } catch (err) {
      setNote({ text: messageFrom(err), bad: true })
      setBusy(false)
    }
  }

  async function disconnect(account: Account) {
    setBusy(true)
    setNote(null)
    try {
      const { revocation } = await theaApi.disconnectAccount(account.name)
      setAccounts(
        (all) =>
          all?.map((a) => (a.name === account.name ? { ...a, status: 'not_configured' } : a)) ??
          null,
      )
      setNote({ text: goodbye(account.label, revocation), bad: revocation === 'unconfirmed' })
    } catch (err) {
      setNote({ text: messageFrom(err), bad: true })
    } finally {
      setBusy(false)
    }
  }

  const connected = accounts?.filter((a) => a.status === 'connected').length
  return (
    <div className="flex flex-col gap-4">
      <p role="status" className={`text-sm ${note?.bad ? 'text-alert' : 'text-muted'}`}>
        {note?.text ?? (connected === undefined ? 'Checking.' : `${connected} connected.`)}
      </p>
      <Columns
        items={ACCOUNT_GROUPS.map((group) => ({
          key: group.title,
          tall: group.accounts.length + 1,
          card: (
            <section className="frame px-6 pt-5 pb-2">
              <h2 className="pb-1 text-lg font-semibold">{group.title}</h2>
              <ul className="flex flex-col divide-y divide-line" aria-busy={accounts === null}>
                {group.accounts.map((account) => (
                  <AccountRow
                    key={account.name}
                    account={account}
                    state={accounts?.find((a) => a.name === account.name)}
                    loading={accounts === null}
                    busy={busy}
                    onConnect={() => connect(account)}
                    onDisconnect={() => disconnect(account)}
                  />
                ))}
              </ul>
            </section>
          ),
        }))}
      />
    </div>
  )
}

function AccountRow({
  account,
  state,
  loading,
  busy,
  onConnect,
  onDisconnect,
}: {
  account: Account
  state: Integration | undefined
  loading: boolean
  busy: boolean
  onConnect: () => void
  onDisconnect: () => void
}) {
  const { label, about, provider } = account
  const connected = state?.status === 'connected'
  const expired = state?.status === 'expired'
  const keys = account.keys ?? PROVIDERS[provider ?? '']?.keys
  const canSignIn = provider !== undefined && (connected || state?.canConnect)

  let detail = `Add ${keys} to the server’s .env, then restart it.`
  if (loading) detail = 'Checking…'
  else if (state && !state.enabled) detail = 'Switched off in THEA’s database.'
  else if (expired) detail = 'The sign-in expired. Connect it again.'
  else if (connected || state?.canConnect) detail = about

  return (
    <li className="flex items-center justify-between gap-4 py-3.5">
      <div className="flex min-w-0 flex-col gap-1">
        <span className="flex items-center gap-2 font-medium">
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
        <span className="text-sm break-words text-muted">{detail}</span>
      </div>
      {canSignIn ? (
        <button
          type="button"
          disabled={busy}
          onClick={connected ? onDisconnect : onConnect}
          aria-label={`${connected ? 'Disconnect' : 'Connect'} ${label}`}
          className={`min-h-11 shrink-0 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-50 ${
            connected
              ? 'text-muted hover:text-alert'
              : 'rounded-full border border-arc bg-arc/20 px-5 text-glint hover:bg-arc/30'
          }`}
        >
          {connected ? 'Disconnect' : 'Connect'}
        </button>
      ) : (
        connected && <span className="shrink-0 text-sm text-glint">Connected</span>
      )}
    </li>
  )
}

type Finish = { state: 'working' | 'done' | 'failed'; text: string }

// Module-level, so React's development double-mount can't spend the one-time code twice.
let finishing: Promise<Finish> | null = null

async function finishFromUrl(provider: string): Promise<Finish> {
  if (window.location.hostname === '127.0.0.1' && !apiToken.get()) {
    // Spotify won't return to "localhost", but that's the address this browser was paired on.
    const url = new URL(window.location.href)
    url.hostname = 'localhost'
    window.location.replace(url)
    return new Promise(() => {}) // the page is leaving; the next one finishes the sign-in
  }
  const label = PROVIDERS[provider]?.label ?? provider
  const params = new URLSearchParams(window.location.search)
  const state = params.get('state')
  const code = params.get('code')
  // The code is single-use, but it still doesn't belong in the address bar or history.
  window.history.replaceState(null, '', window.location.pathname)
  if (params.get('error')) return { state: 'failed', text: `The ${label} sign-in was cancelled.` }
  // Plaid sends no code: the agent fetches the result itself.
  if (!state || (!code && provider !== 'plaid'))
    return { state: 'failed', text: 'There’s no sign-in to finish here. Start from Settings.' }
  try {
    const { name } = await theaApi.finishSignIn(provider, state, code ?? undefined)
    return {
      state: 'done',
      text: `${accountLabel(name)} is connected. It’s available from your next conversation.`,
    }
  } catch (err) {
    return { state: 'failed', text: messageFrom(err) }
  }
}

/** Hands the provider's code to the agent, then says how it went. */
export function SignInResult({ provider }: { provider: string }) {
  const [result, setResult] = useState<Finish>({
    state: 'working',
    text: 'Finishing the sign-in…',
  })

  useEffect(() => {
    let current = true
    finishing ??= finishFromUrl(provider)
    void finishing.then((r) => {
      if (!current) return
      finishing = null // a later sign-in in this tab starts fresh
      setResult(r)
      if (r.state === 'done') play('confirm')
    })
    return () => {
      current = false
    }
  }, [provider])

  return (
    <p role="status" className={result.state === 'failed' ? 'text-alert' : 'text-text'}>
      {result.text}
    </p>
  )
}
