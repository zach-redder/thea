'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'

import {
  ApiError,
  theaApi,
  type SessionDetail,
  type SessionList,
  type SessionSummary,
  type SessionToolCall,
} from '@/lib/api-client'

const PAGE_SIZE = 25

function formatWhen(iso: string | null): string {
  if (!iso) return ''
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(iso),
  )
}

/** Recent conversations, newest first; open one to read it. */
export function SessionLog() {
  const [items, setItems] = useState<SessionSummary[]>([])
  const [hasMore, setHasMore] = useState(false)
  const [state, setState] = useState<'loading' | 'ready' | 'error' | 'unpaired'>('loading')
  const [error, setError] = useState('')
  const [open, setOpen] = useState<SessionDetail | null>(null)

  function apply(page: SessionList, offset: number) {
    setItems((prev) => (offset === 0 ? page.items : [...prev, ...page.items]))
    setHasMore(page.hasMore)
    setState('ready')
  }

  function fail(err: unknown, offset: number) {
    if (offset === 0) setItems([])
    if (err instanceof ApiError && err.status === 401) setState('unpaired')
    else {
      setError(err instanceof ApiError ? err.message : 'Couldn’t reach THEA.')
      setState('error')
    }
  }

  function load(offset: number) {
    theaApi.listSessions(offset, PAGE_SIZE).then(
      (page) => apply(page, offset),
      (err: unknown) => fail(err, offset),
    )
  }

  useEffect(() => {
    let cancelled = false
    theaApi.listSessions(0, PAGE_SIZE).then(
      (page) => !cancelled && apply(page, 0),
      (err: unknown) => !cancelled && fail(err, 0),
    )
    // Deep link from Memory ("from this conversation"): /logs#session-42 opens that conversation.
    const linked = /^#session-(\d+)$/.exec(window.location.hash)
    if (linked) {
      theaApi.session(Number(linked[1])).then(
        (detail) => {
          if (cancelled) return
          setOpen(detail)
          window.requestAnimationFrame(() =>
            document.getElementById(`session-${detail.id}`)?.scrollIntoView({ block: 'start' }),
          )
        },
        () => undefined, // gone or unreadable: the list still shows
      )
    }
    return () => {
      cancelled = true
    }
  }, [])

  async function toggle(id: number) {
    if (open?.id === id) return setOpen(null)
    try {
      setOpen(await theaApi.session(id))
    } catch {
      setOpen(null)
    }
  }

  if (state === 'loading') {
    return (
      <ul className="flex flex-col gap-3" aria-busy="true">
        {[0, 1, 2].map((i) => (
          <li
            key={i}
            className="h-20 animate-pulse rounded-[var(--radius-card)] border border-line bg-panel"
          />
        ))}
      </ul>
    )
  }
  if (state === 'unpaired') {
    return (
      <p className="text-muted">
        This device isn&rsquo;t paired.{' '}
        <Link
          href="/settings"
          className="font-semibold text-arc underline-offset-4 hover:underline"
        >
          Pair it in Settings
        </Link>
        .
      </p>
    )
  }
  if (state === 'error') {
    return (
      <div className="flex items-center gap-4 text-sm">
        <p className="text-alert">{error}</p>
        <button
          type="button"
          onClick={() => load(0)}
          className="font-semibold text-arc hover:underline"
        >
          Try again
        </button>
      </div>
    )
  }
  if (items.length === 0) {
    return (
      <p className="text-muted">
        No conversations yet.{' '}
        <Link href="/" className="font-semibold text-arc hover:underline">
          Say hi
        </Link>
        .
      </p>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      {open && !items.some((s) => s.id === open.id) && (
        <section
          id={`session-${open.id}`}
          aria-label="Linked conversation"
          className="scroll-mt-6 rounded-[var(--radius-card)] border border-arc/40 bg-panel px-5 py-4"
        >
          <p className="mb-3 text-xs text-muted">
            {formatWhen(open.lastActiveAt ?? open.startedAt)}
          </p>
          <ol className="flex flex-col gap-2">
            {open.messages.map((m) => (
              <li key={m.id} className="text-sm leading-relaxed">
                <span className={`font-semibold ${m.role === 'user' ? 'text-arc' : 'text-glint'}`}>
                  {m.role === 'user' ? 'You' : 'THEA'}
                </span>{' '}
                <span className="whitespace-pre-wrap">{m.content}</span>
              </li>
            ))}
            <ToolCalls calls={open.toolCalls} />
          </ol>
        </section>
      )}
      <ul className="flex flex-col gap-3">
        {items.map((s) => (
          <li
            key={s.id}
            id={`session-${s.id}`}
            className="scroll-mt-6 rounded-[var(--radius-card)] border border-line bg-panel"
          >
            <button
              type="button"
              onClick={() => void toggle(s.id)}
              aria-expanded={open?.id === s.id}
              className="flex w-full flex-col gap-1 px-5 py-4 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc"
            >
              <span className="flex items-center justify-between gap-4 text-xs text-muted">
                <span>{formatWhen(s.lastActiveAt ?? s.startedAt)}</span>
                <span>
                  {s.channel} · {s.messageCount} {s.messageCount === 1 ? 'message' : 'messages'}
                </span>
              </span>
              <span className="line-clamp-2 text-[15px]">{s.preview ?? 'Empty conversation'}</span>
            </button>
            {open?.id === s.id && (
              <ol className="flex flex-col gap-2 border-t border-line px-5 py-4">
                {open.messages.map((m) => (
                  <li key={m.id} className="text-sm leading-relaxed">
                    <span
                      className={`font-semibold ${m.role === 'user' ? 'text-arc' : 'text-glint'}`}
                    >
                      {m.role === 'user' ? 'You' : 'THEA'}
                    </span>{' '}
                    <span className="whitespace-pre-wrap">{m.content}</span>
                  </li>
                ))}
                <ToolCalls calls={open.toolCalls} />
              </ol>
            )}
          </li>
        ))}
      </ul>
      {hasMore && (
        <button
          type="button"
          onClick={() => load(items.length)}
          className="self-center rounded-full border border-line px-6 py-2 text-sm font-semibold hover:border-arc"
        >
          Load more
        </button>
      )}
    </div>
  )
}

const OUTCOME: Record<string, string> = {
  done: 'done',
  error: 'failed',
  denied: 'not done',
  pending: 'pending',
}

const WHO: Record<string, string> = {
  zach: 'you approved',
  policy: 'no approval needed',
  timeout: 'no answer',
}

/** What she did during a conversation, for the audit trail: tool, outcome, who allowed it, and what came back. */
function ToolCalls({ calls }: { calls: SessionToolCall[] | undefined }) {
  if (!calls?.length) return null
  return (
    <li className="mt-2 list-none">
      <p className="mb-1 text-xs font-semibold text-muted">What she did</p>
      <ul className="flex flex-col gap-1">
        {calls.map((c) => {
          const failed = c.status === 'error' || c.status === 'denied'
          const who =
            c.status === 'denied' && c.approvedBy === 'zach'
              ? 'you declined'
              : WHO[c.approvedBy ?? '']
          return (
            <li key={c.id}>
              <details className="group rounded-lg border border-line px-3 py-2 text-sm">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-3">
                  <span className="font-mono text-[13px] text-glint">{c.tool}</span>
                  <span className={`text-xs ${failed ? 'text-alert' : 'text-muted'}`}>
                    {OUTCOME[c.status ?? ''] ?? c.status}
                    {who ? `, ${who}` : ''}
                  </span>
                </summary>
                <pre className="mt-2 overflow-x-auto whitespace-pre-wrap font-mono text-xs text-muted">
                  {JSON.stringify(c.arguments.input ?? {}, null, 2)}
                </pre>
                {c.output && (
                  <p className="mt-2 whitespace-pre-wrap text-xs text-text">{c.output}</p>
                )}
              </details>
            </li>
          )
        })}
      </ul>
    </li>
  )
}
