'use client'

import type { KeyboardEvent } from 'react'

/** A few things to pick one from, all in sight. */
export function Segments<T extends string | number | null>({
  label,
  value,
  options,
  onChange,
  className = '',
}: {
  label: string
  value: T
  options: readonly { value: T; label: string }[]
  onChange: (value: T) => void
  className?: string
}) {
  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key]
    if (!step) return
    e.preventDefault()
    const at = options.findIndex((o) => o.value === value)
    const to = (at + step + options.length) % options.length
    onChange(options[to].value)
    e.currentTarget.querySelectorAll<HTMLElement>('[role=radio]')[to]?.focus()
  }
  return (
    <div
      role="radiogroup"
      aria-label={label}
      onKeyDown={onKeyDown}
      className={`flex w-fit max-w-full flex-wrap gap-1 rounded-[1.4rem] border border-line bg-ink/60 p-1 ${className}`}
    >
      {options.map((o) => (
        <button
          key={o.label}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          tabIndex={o.value === value ? 0 : -1}
          onClick={() => onChange(o.value)}
          className={`min-h-9 rounded-full px-2.5 text-sm whitespace-nowrap sm:px-3.5 transition-[background-color,color,box-shadow] duration-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc pointer-coarse:min-h-11 ${
            o.value === value
              ? 'bg-arc/20 font-semibold text-glint shadow-[inset_0_0_0_1px_color-mix(in_oklab,var(--color-arc)_60%,transparent),0_0_16px_-4px_var(--color-arc)]'
              : 'text-muted hover:text-text'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}
