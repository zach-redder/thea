'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'

import { MemoryForm } from '@/components/memory-form'
import {
  ApiError,
  theaApi,
  type MemoryDraft,
  type MemoryItem,
  type MemoryList,
  type MemoryStatus,
} from '@/lib/api-client'
import { play } from '@/lib/sound'

const PAGE_SIZE = 40
const SEARCH_DEBOUNCE_MS = 250
const LEAVE_MS = 300 // matches the row's collapse transition

type Filter = MemoryStatus | 'all'

const FILTERS: { value: Filter; label: string }[] = [
  { value: 'active', label: 'In use' },
  { value: 'superseded', label: 'Corrected' },
  { value: 'forgotten', label: 'Forgotten' },
  { value: 'all', label: 'All' },
]

// Node glow carries salience (1 passing detail ... 5 life event): brighter means it matters more.
const NODE_BY_SALIENCE: Record<number, string> = {
  1: 'size-1.5 bg-muted/70',
  2: 'size-2 bg-arc/55',
  3: 'size-2.5 bg-arc shadow-[0_0_8px_var(--color-arc)]',
  4: 'size-3 bg-arc shadow-[0_0_16px_var(--color-arc)]',
  5: 'size-3.5 bg-glint shadow-[0_0_24px_var(--color-arc)] ring-4 ring-arc/25',
}

const SALIENCE_WORDS: Record<number, string> = {
  1: 'a passing detail',
  2: 'minor',
  3: 'useful',
  4: 'important',
  5: 'a life event',
}

function nodeClass(m: MemoryItem): string {
  if (m.status === 'forgotten') return 'size-2.5 border border-muted/60 bg-ink'
  if (m.status === 'superseded') return 'size-2.5 border border-arc/50 bg-ink'
  return NODE_BY_SALIENCE[m.salience ?? 3] ?? NODE_BY_SALIENCE[3]
}

function when(m: MemoryItem): string | null {
  return m.occurredAt ?? m.createdAt
}

function formatDay(iso: string): string {
  return new Intl.DateTimeFormat(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(new Date(iso))
}

function formatMonth(iso: string | null): string {
  if (!iso) return 'Undated'
  return new Intl.DateTimeFormat(undefined, { month: 'long', year: 'numeric' }).format(
    new Date(iso),
  )
}

function recalledAgo(iso: string): string {
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000)
  if (days <= 0) return 'Used today'
  if (days === 1) return 'Used yesterday'
  if (days < 30) return `Used ${days} days ago`
  return `Last used ${formatDay(iso)}`
}

function groupByMonth(items: MemoryItem[]): { month: string; items: MemoryItem[] }[] {
  const groups: { month: string; items: MemoryItem[] }[] = []
  for (const item of items) {
    const month = formatMonth(when(item))
    const last = groups.at(-1)
    if (last?.month === month) last.items.push(item)
    else groups.push({ month, items: [item] })
  }
  return groups
}

/** Everything THEA remembers, on a timeline: search it, see where each memory came from, forget or delete. */
export function MemoryBrowser() {
  const [filter, setFilter] = useState<Filter>('active')
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [items, setItems] = useState<MemoryItem[]>([])
  const [total, setTotal] = useState(0)
  const [hasMore, setHasMore] = useState(false)
  const [state, setState] = useState<'loading' | 'ready' | 'error' | 'unpaired'>('loading')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [confirming, setConfirming] = useState<number | null>(null)
  const [leaving, setLeaving] = useState<Set<number>>(new Set())
  const [editing, setEditing] = useState<number | 'new' | null>(null)
  const [arriving, setArriving] = useState(true)

  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(query.trim()), SEARCH_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [query])

  function apply(page: MemoryList, offset: number) {
    setItems((prev) => (offset === 0 ? page.items : [...prev, ...page.items]))
    setTotal(page.total)
    setHasMore(page.hasMore)
    setState('ready')
  }

  function fail(err: unknown, offset: number) {
    if (offset === 0) setItems([])
    if (err instanceof ApiError && err.status === 401) setState('unpaired')
    else {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Couldn’t reach THEA. Check she’s running, then try again.',
      )
      setState('error')
    }
  }

  function request(offset: number) {
    return theaApi.listMemories({
      search: search || undefined,
      status: filter === 'all' ? undefined : filter,
      offset,
      limit: PAGE_SIZE,
    })
  }

  useEffect(() => {
    let cancelled = false
    request(0).then(
      (page) => {
        if (cancelled) return
        apply(page, 0)
        // Only the very first arrival animates; filtering and searching should feel instant.
        window.setTimeout(() => setArriving(false), 900)
      },
      (err: unknown) => !cancelled && fail(err, 0),
    )
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- request() reads exactly these
  }, [filter, search])

  function loadMore() {
    request(items.length).then(
      (page) => apply(page, items.length),
      (err: unknown) => fail(err, items.length),
    )
  }

  function leave(id: number, then: () => void) {
    setLeaving((prev) => new Set(prev).add(id))
    window.setTimeout(() => {
      then()
      setLeaving((prev) => {
        const next = new Set(prev)
        next.delete(id)
        return next
      })
    }, LEAVE_MS)
  }

  async function add(draft: MemoryDraft) {
    const saved = await theaApi.addMemory(draft)
    const known = items.some((m) => m.id === saved.id)
    play('confirm')
    setEditing(null)
    setNotice(known ? 'She already knew that.' : '')
    if (known) return
    if (filter === 'active' && !search) {
      setItems((prev) => [saved, ...prev])
      setTotal((t) => t + 1)
    } else {
      setQuery('')
      setSearch('')
      setFilter('active')
    }
  }

  async function correct(old: MemoryItem, draft: MemoryDraft) {
    const saved = await theaApi.correctMemory(old.id, draft)
    play('confirm')
    setEditing(null)
    if (filter === 'active')
      setItems((prev) => [
        ...prev
          .filter((m) => m.id !== saved.id || m.id === old.id)
          .map((m) => (m.id === old.id ? saved : m)),
      ])
    else apply(await request(0), 0)
  }

  async function forget(memory: MemoryItem) {
    setNotice('')
    try {
      const updated = await theaApi.forgetMemory(memory.id)
      play('dismiss')
      if (filter === 'active') {
        leave(memory.id, () => {
          setItems((prev) => prev.filter((m) => m.id !== memory.id))
          setTotal((t) => Math.max(t - 1, 0))
        })
      } else {
        setItems((prev) => prev.map((m) => (m.id === memory.id ? updated : m)))
      }
    } catch (err) {
      setNotice(
        `Couldn’t forget that memory. ${err instanceof ApiError ? err.message : 'THEA didn’t answer.'}`,
      )
    }
  }

  async function remove(memory: MemoryItem) {
    setNotice('')
    setConfirming(null)
    try {
      await theaApi.deleteMemory(memory.id)
      play('remove')
      leave(memory.id, () => {
        setItems((prev) => prev.filter((m) => m.id !== memory.id))
        setTotal((t) => Math.max(t - 1, 0))
      })
    } catch (err) {
      setNotice(
        `Couldn’t delete that memory. ${err instanceof ApiError ? err.message : 'THEA didn’t answer.'}`,
      )
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <label className="relative flex-1">
          <span className="sr-only">Search memories</span>
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search what she remembers"
            maxLength={200}
            className="w-full rounded-full border border-line bg-panel/80 px-5 py-2.5 text-[15px] placeholder:text-muted/80 focus:border-arc focus:shadow-[0_0_0_4px_color-mix(in_oklab,var(--color-arc)_15%,transparent)] focus:outline-none"
          />
        </label>
        <div
          role="radiogroup"
          aria-label="Show"
          className="flex gap-1 rounded-full border border-line bg-panel/80 p-1"
        >
          {FILTERS.map((f) => (
            <button
              key={f.value}
              type="button"
              role="radio"
              aria-checked={filter === f.value}
              onClick={() => setFilter(f.value)}
              className={`rounded-full px-3.5 py-1.5 text-sm transition-colors duration-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc ${
                filter === f.value
                  ? 'bg-arc/20 font-semibold text-glint'
                  : 'text-muted hover:text-text'
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      {state === 'ready' &&
        (editing === 'new' ? (
          <MemoryForm action="Remember this" onSave={add} onCancel={() => setEditing(null)} />
        ) : (
          <button
            type="button"
            onClick={() => setEditing('new')}
            className="min-h-11 rounded-full border border-arc bg-arc/20 px-5 text-sm font-semibold text-glint transition-colors hover:bg-arc/30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40 self-start"
          >
            Add a memory
          </button>
        ))}

      {notice && (
        <p role="alert" className="text-sm text-alert">
          {notice}
        </p>
      )}

      {state === 'loading' && (
        <ul className="flex flex-col gap-5 pl-8" aria-busy="true" aria-label="Loading memories">
          {[0, 1, 2, 3].map((i) => (
            <li key={i} className="h-12 animate-pulse rounded-xl bg-panel/70" />
          ))}
        </ul>
      )}

      {state === 'unpaired' && (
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
      )}

      {state === 'error' && (
        <div className="flex items-center gap-4 text-sm">
          <p className="text-alert">{error}</p>
          <button
            type="button"
            onClick={() => {
              setState('loading')
              request(0).then(
                (page) => apply(page, 0),
                (err: unknown) => fail(err, 0),
              )
            }}
            className="font-semibold text-arc hover:underline"
          >
            Try again
          </button>
        </div>
      )}

      {state === 'ready' && items.length === 0 && (
        <div className="flex flex-col gap-2 py-6">
          {search ? (
            <p className="text-muted">No memories mention &ldquo;{search}&rdquo;.</p>
          ) : filter === 'active' ? (
            <>
              <p className="text-lg">Nothing remembered yet.</p>
              <p className="max-w-prose text-muted">
                Tell THEA something worth keeping, like a plan, a preference or a date. It shows up
                here once the conversation ends.{' '}
                <Link href="/" className="font-semibold text-arc hover:underline">
                  Talk to THEA
                </Link>
              </p>
            </>
          ) : (
            <p className="text-muted">Nothing here.</p>
          )}
        </div>
      )}

      {state === 'ready' && items.length > 0 && (
        <>
          <p className="text-sm text-muted" aria-live="polite">
            {total} {total === 1 ? 'memory' : 'memories'}
          </p>
          <div className="relative">
            {/* The signal line: the timeline every memory hangs from. */}
            <span
              aria-hidden
              className="absolute top-2 bottom-2 left-[11px] w-px bg-gradient-to-b from-arc/60 via-line to-transparent"
            />
            <div className="flex flex-col gap-8">
              {groupByMonth(items).map((group) => (
                <section key={group.month} aria-label={group.month} className="flex flex-col gap-1">
                  <h2 className="sticky top-0 z-10 -ml-1 w-fit rounded-full bg-ink/85 py-1 pr-3 pl-9 text-sm font-semibold text-muted backdrop-blur">
                    {group.month}
                  </h2>
                  <ol className="flex flex-col">
                    {group.items.map((m, index) => (
                      <li
                        key={m.id}
                        className={`grid transition-[grid-template-rows,opacity] duration-300 ease-out ${
                          leaving.has(m.id)
                            ? 'grid-rows-[0fr] opacity-0'
                            : 'grid-rows-[1fr] opacity-100'
                        }`}
                      >
                        <div className="overflow-hidden">
                          {editing === m.id ? (
                            <MemoryForm
                              draft={{ content: m.content, salience: m.salience ?? undefined }}
                              action="Save correction"
                              onSave={(draft) => correct(m, draft)}
                              onCancel={() => setEditing(null)}
                            />
                          ) : (
                            <MemoryRow
                              memory={m}
                              kindleDelay={arriving ? Math.min(index, 10) * 60 : null}
                              confirming={confirming === m.id}
                              onEdit={() => setEditing(m.id)}
                              onForget={() => void forget(m)}
                              onAskDelete={() => setConfirming(m.id)}
                              onCancelDelete={() => setConfirming(null)}
                              onDelete={() => void remove(m)}
                            />
                          )}
                        </div>
                      </li>
                    ))}
                  </ol>
                </section>
              ))}
            </div>
          </div>
          {hasMore && (
            <button
              type="button"
              onClick={loadMore}
              className="self-center rounded-full border border-line px-6 py-2 text-sm font-semibold transition-colors hover:border-arc focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc"
            >
              Show older memories
            </button>
          )}
        </>
      )}
    </div>
  )
}

function MemoryRow({
  memory: m,
  kindleDelay,
  confirming,
  onEdit,
  onForget,
  onAskDelete,
  onCancelDelete,
  onDelete,
}: {
  memory: MemoryItem
  kindleDelay: number | null
  confirming: boolean
  onEdit: () => void
  onForget: () => void
  onAskDelete: () => void
  onCancelDelete: () => void
  onDelete: () => void
}) {
  const date = when(m)
  const muted = m.status !== 'active'
  const importance = SALIENCE_WORDS[m.salience ?? 3]

  return (
    <article className="group grid grid-cols-[24px_1fr] gap-x-3 rounded-xl py-3 pr-2 transition-colors duration-200 hover:bg-panel/60">
      <span className="flex h-6 items-center justify-center">
        <span
          className={`rounded-full transition-all duration-500 ${nodeClass(m)}`}
          style={
            kindleDelay === null
              ? undefined
              : { animation: `kindle 600ms ease-out ${kindleDelay}ms both` }
          }
          role="img"
          aria-label={
            m.status === 'active'
              ? `Importance: ${importance}`
              : m.status === 'forgotten'
                ? 'Forgotten'
                : 'Corrected'
          }
        />
      </span>
      <div className="flex min-w-0 flex-col gap-1.5">
        <p className={`max-w-[68ch] text-[15px] leading-relaxed ${muted ? 'text-muted' : ''}`}>
          {m.status === 'superseded' && <span className="sr-only">Corrected: </span>}
          <span
            className={m.status === 'superseded' ? 'line-through decoration-arc/40' : undefined}
          >
            {m.content}
          </span>
        </p>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
          {date && <time dateTime={date}>{formatDay(date)}</time>}
          {m.relatedName && (
            <span className="rounded-full border border-arc/30 bg-arc/10 px-2 py-0.5 text-glint">
              {m.relatedName}
            </span>
          )}
          {m.conversationId !== null && (
            <Link
              href={`/logs#session-${m.conversationId}`}
              className="underline-offset-4 hover:text-arc hover:underline focus-visible:outline-2 focus-visible:outline-arc"
            >
              From this conversation
            </Link>
          )}
          {m.status === 'active' && m.lastRecalledAt && (
            <span>{recalledAgo(m.lastRecalledAt)}</span>
          )}
          {m.status === 'forgotten' && <span>Forgotten, so she won&rsquo;t use it</span>}
          {m.status === 'superseded' && <span>Replaced by a correction</span>}

          <span className="ml-auto flex items-center gap-3 text-muted/80">
            {confirming ? (
              <>
                <span className="text-text">Delete for good?</span>
                <button
                  type="button"
                  onClick={onDelete}
                  className="-my-3 px-1 py-3 font-semibold text-alert hover:underline"
                >
                  Delete
                </button>
                <button
                  type="button"
                  onClick={onCancelDelete}
                  className="-my-3 px-1 py-3 font-semibold hover:text-text"
                >
                  Keep
                </button>
              </>
            ) : (
              <>
                {m.status === 'active' && (
                  <button
                    type="button"
                    onClick={onEdit}
                    className="-my-3 px-1 py-3 font-semibold hover:text-glint focus-visible:outline-2 focus-visible:outline-arc"
                  >
                    Correct
                  </button>
                )}
                {m.status === 'active' && (
                  <button
                    type="button"
                    onClick={onForget}
                    className="-my-3 px-1 py-3 font-semibold hover:text-glint focus-visible:outline-2 focus-visible:outline-arc"
                  >
                    Forget
                  </button>
                )}
                <button
                  type="button"
                  onClick={onAskDelete}
                  className="-my-3 px-1 py-3 font-semibold hover:text-alert focus-visible:outline-2 focus-visible:outline-arc"
                >
                  Delete
                </button>
              </>
            )}
          </span>
        </div>
      </div>
    </article>
  )
}
