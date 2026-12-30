'use client'

import { LoadGate } from '@/components/load-gate'
import { theaApi } from '@/lib/api-client'
import { useLoaded } from '@/lib/use-loaded'

const NAMES: Record<string, string> = { postgres: 'Database', redis: 'Short-term memory' }

/** Her parts, and whether each one answers. */
export function HealthBoard() {
  const health = useLoaded(theaApi.healthDetailed)
  const room = useLoaded(theaApi.listening)
  if (health.state !== 'ready' || !health.data)
    return <LoadGate state={health.state} error={health.error} onRetry={health.reload} rows={1} />

  const parts = [
    { name: 'Agent', ok: true, detail: `Version ${health.data.version}` },
    ...health.data.dependencies.map((d) => ({
      name: NAMES[d.name] ?? d.name,
      ok: d.ok,
      detail: d.ok ? 'Answering' : (d.detail ?? 'Not answering'),
    })),
  ]
  if (room.data)
    parts.push({
      name: 'Room microphone',
      ok: !(room.data.on && room.data.problem),
      detail: !room.data.on
        ? 'Turned off'
        : (room.data.problem ?? (room.data.listening ? 'Listening' : 'Opening')),
    })
  return (
    <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {parts.map((p) => (
        <li
          key={p.name}
          className="flex items-start gap-3 rounded-xl border border-line bg-panel/60 px-4 py-3"
        >
          <span
            aria-hidden
            className={`mt-1.5 size-2.5 shrink-0 rounded-full ${p.ok ? 'bg-glint shadow-[0_0_12px_var(--color-arc)]' : 'bg-alert'}`}
          />
          <span className="min-w-0">
            <span className="block font-medium">{p.name}</span>
            <span className={`block text-sm break-words ${p.ok ? 'text-muted' : 'text-alert'}`}>
              {p.detail}
            </span>
          </span>
        </li>
      ))}
    </ul>
  )
}
