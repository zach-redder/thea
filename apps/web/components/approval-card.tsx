'use client'

import { useEffect, useState } from 'react'

import type { PendingApproval } from '@/lib/api-client'

type Props = {
  approval: PendingApproval
  busy: boolean
  onDecide: (approved: boolean) => void
}

function secondsLeft(expiresAt: string): number {
  return Math.max(0, Math.round((new Date(expiresAt).getTime() - Date.now()) / 1000))
}

function preview(args: Record<string, unknown>): [string, string][] {
  return (
    Object.entries(args)
      // Every field, never a subset: he approves exactly what will run.
      .filter(([, v]) => v !== null && v !== undefined && v !== '')
      .map(([k, v]) => [
        k.replace(/([A-Z])/g, ' $1').toLowerCase(),
        v === null || v === undefined || v === ''
          ? '(empty)'
          : typeof v === 'string'
            ? v
            : JSON.stringify(v),
      ])
  )
}

/**
 * THEA is holding something outward-facing until Zach says yes. The draft is shown as she'd send it;
 * the ring drains as the approval window runs out (no answer means no).
 */
export function ApprovalCard({ approval, busy, onDecide }: Props) {
  const total = Math.max(1, secondsLeft(approval.expiresAt))
  const [left, setLeft] = useState(total)

  useEffect(() => {
    const timer = setInterval(() => setLeft(secondsLeft(approval.expiresAt)), 1000)
    return () => clearInterval(timer)
  }, [approval.expiresAt])

  const fields = preview(approval.arguments)
  const expired = left === 0

  return (
    <li
      className="approval-in self-stretch rounded-[var(--radius-card)] border border-arc/50 bg-panel px-5 py-4 shadow-[0_0_32px_-12px_var(--color-arc)]"
      aria-label={`THEA wants to: ${approval.summary}`}
    >
      <div className="flex items-start gap-4">
        <svg viewBox="0 0 36 36" className="mt-0.5 size-9 shrink-0 -rotate-90" aria-hidden="true">
          <circle cx="18" cy="18" r="15" fill="none" className="stroke-line" strokeWidth="3" />
          <circle
            cx="18"
            cy="18"
            r="15"
            fill="none"
            className="stroke-arc transition-[stroke-dashoffset] duration-1000 ease-linear"
            strokeWidth="3"
            strokeLinecap="round"
            strokeDasharray={94.25}
            strokeDashoffset={94.25 * (1 - left / total)}
          />
        </svg>
        <div className="min-w-0 flex-1">
          <p className="text-[15px] font-semibold leading-snug text-text">{approval.summary}</p>
          <p className="mt-0.5 text-xs text-muted">
            {expired ? 'Timed out, so it won’t happen.' : `Waiting for your go-ahead · ${left}s`}
          </p>
          {fields.length > 0 && (
            <dl className="mt-3 grid max-h-72 grid-cols-[auto_1fr] gap-x-3 gap-y-1 overflow-y-auto text-sm">
              {fields.map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-muted">{k}</dt>
                  <dd className="break-words whitespace-pre-wrap text-text">{v}</dd>
                </div>
              ))}
            </dl>
          )}
        </div>
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <button
          type="button"
          disabled={busy || expired}
          onClick={() => onDecide(false)}
          className="min-h-11 rounded-full border border-line px-5 text-sm font-semibold text-text transition-colors hover:border-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-glint disabled:opacity-50"
        >
          Don&rsquo;t
        </button>
        <button
          type="button"
          disabled={busy || expired}
          onClick={() => onDecide(true)}
          className="min-h-11 rounded-full bg-arc px-5 text-sm font-semibold text-ink transition-opacity hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-50"
        >
          Go ahead
        </button>
      </div>
    </li>
  )
}
