'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'

import { LoadGate } from '@/components/load-gate'
import { theaApi, type LifeItem } from '@/lib/api-client'
import { errorText, useLoaded } from '@/lib/use-loaded'

const PAGE_SIZE = 50
const SEARCH_DEBOUNCE_MS = 250

const KINDS: Record<string, string> = {
  github: 'GitHub',
  calendar: 'Calendar',
  phone: 'Saved from your phone',
}

function months(items: LifeItem[]): { month: string; items: LifeItem[] }[] {
  const format = new Intl.DateTimeFormat(undefined, { month: 'long', year: 'numeric' })
  const groups: { month: string; items: LifeItem[] }[] = []
  for (const item of items) {
    const month = format.format(new Date(item.occurredAt))
    const last = groups.at(-1)
    if (last?.month === month) last.items.push(item)
    else groups.push({ month, items: [item] })
  }
  return groups
}

export function LifeLog() {
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [moreError, setMoreError] = useState('')
  const { data, setData, state, error, busy, reload } = useLoaded(
    () => theaApi.lifeLog({ search: search || undefined, limit: PAGE_SIZE }),
    search,
  )

  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(query.trim()), SEARCH_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [query])

  async function older(from: NonNullable<typeof data>) {
    setMoreError('')
    try {
      const page = await theaApi.lifeLog({
        search: search || undefined,
        offset: from.items.length,
        limit: PAGE_SIZE,
      })
      // If a search or refresh replaced the list meanwhile, this page belongs to the old one.
      setData((prev) => (prev === from ? { ...page, items: [...from.items, ...page.items] } : prev))
    } catch (err) {
      setMoreError(errorText(err))
    }
  }

  return (
    <section className="flex flex-col gap-6 pt-6">
      <header className="flex flex-col gap-2 pr-14 lg:pr-0">
        <h1 className="text-3xl font-bold tracking-tight">Life log</h1>
        <p className="max-w-prose text-muted">
          What happened and what mattered, by the day it happened.
        </p>
      </header>
      <label>
        <span className="sr-only">Search your life log</span>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search your life log"
          maxLength={200}
          className="min-h-11 w-full rounded-full border border-line bg-panel/80 px-5 text-base placeholder:text-muted/80 focus:border-arc focus:outline-none"
        />
      </label>
      {state !== 'ready' && <LoadGate state={state} error={error} onRetry={reload} rows={5} />}
      {data && state === 'ready' && data.items.length === 0 && (
        <p className="max-w-prose text-muted">
          {search
            ? `Nothing mentions “${search}”.`
            : 'Nothing here yet. Things worth keeping from your conversations and accounts will collect here.'}
        </p>
      )}
      {data && state !== 'unpaired' && data.items.length > 0 && (
        <div
          className={`flex flex-col gap-10 transition-opacity duration-200 ${busy ? 'opacity-50' : ''}`}
          aria-busy={busy}
        >
          {months(data.items).map((group) => (
            <section key={group.month} className="flex flex-col gap-2">
              <h2 className="text-xl font-semibold">{group.month}</h2>
              <ol className="flex flex-col">
                {group.items.map((item) => (
                  <Entry key={item.id} item={item} />
                ))}
              </ol>
            </section>
          ))}
          {moreError && (
            <p role="alert" className="text-sm text-alert">
              {moreError}
            </p>
          )}
          {data.hasMore && (
            <button
              type="button"
              onClick={() => void older(data)}
              className="min-h-11 self-center rounded-full border border-line px-6 text-sm font-semibold transition-colors hover:border-arc focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc"
            >
              Show older
            </button>
          )}
        </div>
      )}
    </section>
  )
}

function Entry({ item }: { item: LifeItem }) {
  const at = new Date(item.occurredAt)
  return (
    <li className="grid grid-cols-[3.5rem_1fr] gap-x-4 border-l border-line py-3 pl-4">
      <time dateTime={item.occurredAt} className="text-muted">
        <span className="block text-2xl leading-none font-semibold text-text">{at.getDate()}</span>
        <span className="text-xs">
          {new Intl.DateTimeFormat(undefined, { weekday: 'short' }).format(at)}
        </span>
      </time>
      <div className="flex min-w-0 flex-col gap-1">
        <p className="max-w-[68ch] leading-relaxed break-words">{item.content}</p>
        {item.conversationId !== null ? (
          <Link
            href={`/logs#session-${item.conversationId}`}
            className="w-fit text-xs text-muted underline-offset-4 hover:text-arc hover:underline focus-visible:outline-2 focus-visible:outline-arc"
          >
            From this conversation
          </Link>
        ) : (
          KINDS[item.kind] && <span className="text-xs text-muted">{KINDS[item.kind]}</span>
        )}
      </div>
    </li>
  )
}
