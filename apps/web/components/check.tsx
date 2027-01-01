import type { ReactNode } from 'react'

/** A box to tick, with its words. */
export function Check({
  on,
  onChange,
  children,
}: {
  on: boolean
  onChange: (on: boolean) => void
  children: ReactNode
}) {
  return (
    <label className="group flex min-h-11 w-fit cursor-pointer items-center gap-3">
      <input
        type="checkbox"
        checked={on}
        onChange={(e) => onChange(e.target.checked)}
        className="peer sr-only"
      />
      <span
        aria-hidden
        className="grid size-6 shrink-0 place-items-center rounded-lg border-2 border-arc/50 text-transparent transition-colors duration-200 group-hover:border-arc peer-checked:border-arc peer-checked:bg-arc peer-checked:text-ink peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-arc"
      >
        <svg viewBox="0 0 24 24" className="size-4 fill-none stroke-current">
          <path d="M5 12.5l4.5 4.5L19 7.5" strokeWidth="3" strokeLinecap="round" />
        </svg>
      </span>
      {children}
    </label>
  )
}
