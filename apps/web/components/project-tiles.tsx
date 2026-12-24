'use client'

import { theaApi, type ProjectTile } from '@/lib/api-client'
import { formatTime } from '@/lib/dates'
import { useLoaded } from '@/lib/use-loaded'

const DOT: Record<ProjectTile['health'], string> = {
  ok: 'bg-arc shadow-[0_0_10px_var(--color-arc)]',
  problem: 'bg-alert',
  idle: 'border border-muted',
}

/** How Zach's deployed projects are doing. Shows nothing until a platform is connected. */
export function ProjectTiles({ className = '' }: { className?: string }) {
  const { data, state, error, reload } = useLoaded(theaApi.projects)
  if (state === 'error')
    return (
      <p role="alert" className="text-sm text-alert">
        Your projects didn&rsquo;t load. {error}{' '}
        <button type="button" onClick={reload} className="min-h-11 font-semibold underline">
          Try again
        </button>
      </p>
    )
  if (!data || data.items.length === 0) return null

  const rank = { problem: 0, ok: 1, idle: 2 }
  const items = [...data.items].sort((a, b) => rank[a.health] - rank[b.health])
  const checked = items.map((i) => i.checkedAt).sort()[0]
  return (
    <section aria-labelledby="projects" className={`@container flex flex-col gap-4 ${className}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 id="projects" className="text-lg font-semibold">
          Projects
        </h2>
        <p className="text-sm text-muted">Checked at {formatTime(checked)}</p>
      </div>
      <ul className="grid gap-x-10 @xl:grid-cols-2 @4xl:grid-cols-3 @7xl:grid-cols-4">
        {items.map((p, n) => (
          <li
            key={`${p.platform}-${p.name}-${n}`}
            className="flex items-center gap-4 border-t border-line py-3"
          >
            <span aria-hidden className={`size-2.5 shrink-0 rounded-full ${DOT[p.health]}`} />
            <div className="min-w-0">
              <p className="font-medium break-words">{p.name}</p>
              <p className="text-sm text-muted">
                {p.platform}:{' '}
                <span className={p.health === 'problem' ? 'text-alert' : ''}>{p.state}</span>
              </p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
