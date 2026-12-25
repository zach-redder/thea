'use client'

import { useState } from 'react'

import { LoadGate } from '@/components/load-gate'
import { theaApi, type TurnTiming } from '@/lib/api-client'
import { formatTime } from '@/lib/dates'
import { useLoaded } from '@/lib/use-loaded'

const CHANNELS: Record<string, string> = {
  web: 'App',
  phone: 'Phone',
  desktop: 'Desktop',
  voice: 'Room',
}

const seconds = (ms: number) =>
  ms < 100 ? `${ms} ms` : `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`
const stage = (turn: TurnTiming, name: string) => turn.stages.find((s) => s.name === name)?.ms

function typical(turns: TurnTiming[], name: string): number | null {
  const all = turns.map((t) => stage(t, name)).filter((ms) => ms !== undefined)
  return all.length ? all.sort((a, b) => a - b)[Math.floor(all.length / 2)] : null
}

/** How long her last answers took, stage by stage. Times only: what was said isn't kept here. */
export function SpeedLog() {
  const { data, state, error, reload } = useLoaded(theaApi.timings)
  const [channel, setChannel] = useState('all')
  const all = data?.items ?? []
  const used = ['all', ...Object.keys(CHANNELS).filter((c) => all.some((t) => t.channel === c))]
  const turns = channel === 'all' ? all : all.filter((t) => t.channel === channel)
  const longest = Math.max(1, ...turns.map((t) => stage(t, 'done') ?? 0))

  if (state === 'unpaired') return null
  return (
    <section aria-labelledby="speed" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <h2 id="speed" className="text-xl font-semibold">
          Speed
        </h2>
        {used.length > 2 && (
          <div
            role="group"
            aria-label="Where you talked to her"
            className="flex gap-1 rounded-full border border-line bg-panel/80 p-1"
          >
            {used.map((c) => (
              <button
                key={c}
                type="button"
                aria-pressed={channel === c}
                onClick={() => setChannel(c)}
                className={`min-h-9 rounded-full px-3.5 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-arc ${
                  channel === c
                    ? 'bg-arc/20 font-semibold text-glint'
                    : 'text-muted hover:text-text'
                }`}
              >
                {c === 'all' ? 'All' : CHANNELS[c]}
              </button>
            ))}
          </div>
        )}
        <button
          type="button"
          onClick={reload}
          className="min-h-11 text-sm font-semibold text-arc hover:underline focus-visible:outline-2 focus-visible:outline-arc"
        >
          Refresh
        </button>
      </div>
      {state !== 'ready' && <LoadGate state={state} error={error} onRetry={reload} />}
      {state === 'ready' && all.length === 0 && (
        <p className="text-muted">Nothing measured yet. Talk to her and it shows up here.</p>
      )}
      {turns.length > 0 && (
        <>
          <p className="text-muted">
            Typical answer: <Typical ms={typical(turns, 'first words')} /> to the first words
            {typical(turns, 'first sound') !== null && (
              <>
                , <Typical ms={typical(turns, 'first sound')} /> to her voice
              </>
            )}
            , <Typical ms={typical(turns, 'done')} /> until done.
          </p>
          <div className="relative overflow-x-auto rounded-xl border border-line bg-panel/60">
            <table className="w-full min-w-2xl text-left text-sm tabular-nums">
              <thead className="text-xs text-muted">
                <tr>
                  {['When', 'Where', 'First words', 'First sound', 'Done', '', 'Tools'].map(
                    (h, i) => (
                      <th key={i} scope="col" className="px-4 py-3 font-medium">
                        {h || <span className="sr-only">Length</span>}
                      </th>
                    ),
                  )}
                </tr>
              </thead>
              <tbody>
                {turns.map((t, i) => (
                  <Row key={`${t.at}-${i}`} turn={t} longest={longest} />
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}

function Typical({ ms }: { ms: number | null }) {
  return <span className="font-semibold text-text">{ms === null ? 'unknown' : seconds(ms)}</span>
}

function Row({ turn, longest }: { turn: TurnTiming; longest: number }) {
  const cell = (name: string) => {
    const ms = stage(turn, name)
    return ms === undefined ? <span className="text-muted">None</span> : seconds(ms)
  }
  const done = stage(turn, 'done') ?? 0
  const first = Math.min(stage(turn, 'first words') ?? done, done)
  return (
    <tr className="border-t border-line align-top">
      <td className="px-4 py-2.5 whitespace-nowrap text-muted">
        <time dateTime={turn.at}>{formatTime(turn.at)}</time>
      </td>
      <td className="px-4 py-2.5">{CHANNELS[turn.channel] ?? turn.channel}</td>
      <td className="px-4 py-2.5 whitespace-nowrap">{cell('first words')}</td>
      <td className="px-4 py-2.5 whitespace-nowrap">{cell('first sound')}</td>
      <td className="px-4 py-2.5 whitespace-nowrap">{cell('done')}</td>
      <td className="w-1/3 min-w-32 px-4 py-2.5">
        {/* Waiting is lit, talking is dim: the lit part is what feels slow. */}
        <span
          aria-hidden
          title={`${seconds(first)} waiting, ${seconds(done - first)} answering`}
          className="mt-1.5 flex h-2 gap-0.5"
        >
          <span className="rounded-sm bg-arc" style={{ width: `${(first / longest) * 100}%` }} />
          <span
            className="rounded-sm bg-arc/30"
            style={{ width: `${((done - first) / longest) * 100}%` }}
          />
        </span>
      </td>
      <td className="px-4 py-2.5 text-muted">
        {turn.tools
          .map((tool) => `${tool.name.replaceAll('_', ' ')} ${seconds(tool.ms)}`)
          .join(', ')}
      </td>
    </tr>
  )
}
