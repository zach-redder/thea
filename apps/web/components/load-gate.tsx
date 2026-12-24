'use client'

import Link from 'next/link'

import type { LoadState } from '@/lib/use-loaded'

/** Loading, unpaired and error states, the same on every page. Renders nothing once ready. */
export function LoadGate({
  state,
  error,
  onRetry,
  rows = 3,
}: {
  state: LoadState
  error: string
  onRetry: () => void
  rows?: number
}) {
  if (state === 'loading')
    return (
      <div className="flex flex-col gap-4" role="status" aria-label="Loading">
        {Array.from({ length: rows }, (_, i) => (
          <div key={i} className="h-16 animate-pulse rounded-xl bg-panel/70" />
        ))}
      </div>
    )
  if (state === 'unpaired')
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
  if (state === 'error')
    return (
      <div className="flex items-center gap-4 text-sm" role="alert">
        <p className="text-alert">{error}</p>
        <button
          type="button"
          onClick={onRetry}
          className="min-h-11 px-2 font-semibold text-arc hover:underline focus-visible:outline-2 focus-visible:outline-arc"
        >
          Try again
        </button>
      </div>
    )
  return null
}
