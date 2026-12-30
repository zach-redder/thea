import type { CSSProperties } from 'react'

import type { HabitStatus } from '@/lib/api-client'

const SPARKS = Array.from({ length: 10 }, (_, i) => i * 36)

/** One day of one habit. Tap to close the ring; tap again to open it. */
export function HabitRing({
  label,
  status,
  due,
  size = 'large',
  celebrate = false,
  onToggle,
}: {
  label: string
  status: HabitStatus | null
  due: boolean
  size?: 'large' | 'small'
  celebrate?: boolean
  onToggle: () => void
}) {
  const done = status === 'done'
  const said = status === 'skipped' ? ', skipped' : status === 'missed' ? ', missed' : ''
  return (
    <button
      type="button"
      aria-pressed={done}
      aria-label={`${label}${said}`}
      onClick={onToggle}
      className="group relative flex size-11 shrink-0 items-center justify-center rounded-full transition-transform duration-150 focus-visible:outline-2 focus-visible:outline-arc active:scale-90"
    >
      {celebrate &&
        SPARKS.map((angle) => (
          <span
            key={angle}
            aria-hidden
            className="spark absolute h-2 w-0.5 rounded-full bg-glint"
            style={{ '--angle': `${angle}deg` } as CSSProperties}
          />
        ))}
      <svg
        viewBox="0 0 40 40"
        aria-hidden
        className={`${size === 'large' ? 'size-10' : 'size-7'} transition-[filter] duration-500 ${
          done ? 'drop-shadow-[0_0_6px_var(--color-arc)]' : ''
        }`}
      >
        <circle
          cx="20"
          cy="20"
          r="16"
          fill="none"
          strokeWidth="3"
          strokeDasharray={due || done ? undefined : '2 5'}
          className="stroke-line transition-colors group-hover:stroke-muted"
        />
        {done && (
          <>
            <circle
              cx="20"
              cy="20"
              r="16"
              fill="none"
              strokeWidth="3"
              pathLength={1}
              transform="rotate(-90 20 20)"
              className="ring-close stroke-arc"
            />
            <path
              d="m13 20.5 5 5 9.5-10.5"
              fill="none"
              strokeWidth="3"
              strokeLinecap="round"
              strokeLinejoin="round"
              className="stroke-glint"
            />
          </>
        )}
        {status === 'skipped' && (
          <path d="M14 20h12" strokeWidth="3" strokeLinecap="round" className="stroke-muted" />
        )}
        {status === 'missed' && (
          <path
            d="m15 15 10 10m0-10L15 25"
            strokeWidth="3"
            strokeLinecap="round"
            className="stroke-muted"
          />
        )}
      </svg>
    </button>
  )
}

export function streakText(habit: {
  streak: number
  best: number
  streakUnit: 'day' | 'week'
}): string {
  const { streak, best, streakUnit } = habit
  if (streak === 0) return best > 0 ? `Best run: ${best} ${streakUnit}${best === 1 ? '' : 's'}` : ''
  const run = `${streak} ${streakUnit}${streak === 1 ? '' : 's'} running`
  return streak >= best && streak > 2 ? `${run}, your best yet` : run
}
