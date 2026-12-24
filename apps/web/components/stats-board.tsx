'use client'

import Link from 'next/link'
import { useState } from 'react'

import { LoadGate } from '@/components/load-gate'
import { ProjectTiles } from '@/components/project-tiles'
import { StatChart } from '@/components/stat-chart'
import { theaApi, type StatRange } from '@/lib/api-client'
import { useLoaded } from '@/lib/use-loaded'

const RANGES: { value: StatRange; label: string }[] = [
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
  { value: '90d', label: '90 days' },
]

export function StatsBoard() {
  const [range, setRange] = useState<StatRange>('7d')
  const { data, state, error, busy, reload } = useLoaded(() => theaApi.stats(range), range)

  return (
    <section className="flex flex-col gap-8 pt-6">
      <header className="flex flex-col gap-4">
        <h1 className="text-3xl font-bold tracking-tight">Stats</h1>
        <div
          role="radiogroup"
          aria-label="Time range"
          className="flex w-fit gap-1 rounded-full border border-line bg-panel/80 p-1"
        >
          {RANGES.map((r) => (
            <button
              key={r.value}
              type="button"
              role="radio"
              aria-checked={range === r.value}
              onClick={() => setRange(r.value)}
              className={`min-h-11 rounded-full px-4 text-sm transition-colors duration-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc ${
                range === r.value
                  ? 'bg-arc/20 font-semibold text-glint'
                  : 'text-muted hover:text-text'
              }`}
            >
              {r.label}
            </button>
          ))}
        </div>
      </header>
      {state !== 'ready' && <LoadGate state={state} error={error} onRetry={reload} />}
      {data && state !== 'unpaired' && data.items.length === 0 && (
        <div className="flex max-w-prose flex-col gap-2 text-muted">
          <p className="text-lg text-text">No numbers for this range yet.</p>
          <p>
            Check off a{' '}
            <Link href="/habits" className="font-semibold text-arc hover:underline">
              habit
            </Link>
            , connect GitHub or your calendar in{' '}
            <Link href="/settings" className="font-semibold text-arc hover:underline">
              Settings
            </Link>
            , or send sleep and steps from your phone.
          </p>
        </div>
      )}
      {data && state !== 'unpaired' && (
        <div
          className={`grid gap-x-10 gap-y-8 transition-opacity duration-200 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4 ${busy ? 'opacity-50' : ''}`}
          aria-busy={busy}
        >
          {data.items.map((s) => (
            <StatChart
              key={`${s.area}-${s.name}-${data.rangeDays}`}
              series={s}
              days={data.rangeDays}
            />
          ))}
        </div>
      )}
      {state !== 'unpaired' && <ProjectTiles />}
    </section>
  )
}
