'use client'

import { useEffect, useRef, useState, type KeyboardEvent } from 'react'

import { Icon } from '@/components/icons'
import { Popup } from '@/components/popup'
import { addDays, addMonths, monthDays } from '@/lib/calendar'
import { formatDay } from '@/lib/dates'

const STEPS: Record<string, number> = {
  ArrowLeft: -1,
  ArrowRight: 1,
  ArrowUp: -7,
  ArrowDown: 7,
}
const BUTTON =
  'grid size-10 place-items-center rounded-full text-sm transition-colors focus-visible:outline-2 focus-visible:outline-arc'

/** A day, picked from a month. Arrow keys move by day and week, Page Up and Page Down by month. */
export function DateField({
  label,
  value,
  today,
  onChange,
  clearable = false,
  className = '',
}: {
  label: string
  /** YYYY-MM-DD, or empty. */
  value: string
  today: string
  onChange: (day: string) => void
  clearable?: boolean
  className?: string
}) {
  const button = useRef<HTMLButtonElement>(null)
  const [aim, setAim] = useState<string | null>(null) // null: closed
  const open = aim !== null

  function close() {
    setAim(null)
    button.current?.focus()
  }
  function pick(day: string) {
    onChange(day)
    close()
  }

  return (
    <>
      <button
        ref={button}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`${label}: ${value ? formatDay(value, { dateStyle: 'full' }) : 'not set'}`}
        onClick={() => setAim(open ? null : value || today)}
        className={`control-box justify-between ${className}`}
      >
        <span className={value ? '' : 'text-muted'}>
          {value ? formatDay(value, { dateStyle: 'medium' }) : 'Pick a day'}
        </span>
        <Icon name="calendar" className="size-4 shrink-0 text-arc" />
      </button>
      {open && (
        <Popup anchor={button} onClose={() => setAim(null)}>
          <Month
            label={label}
            aim={aim}
            value={value}
            today={today}
            onAim={setAim}
            onPick={pick}
            onClose={close}
          />
          {clearable && value && (
            <button
              type="button"
              onClick={() => pick('')}
              className="mx-3 mb-2 min-h-11 text-sm font-semibold text-muted hover:text-text focus-visible:outline-2 focus-visible:outline-arc"
            >
              No day
            </button>
          )}
        </Popup>
      )}
    </>
  )
}

function Month({
  label,
  aim,
  value,
  today,
  onAim,
  onPick,
  onClose,
}: {
  label: string
  aim: string
  value: string
  today: string
  onAim: (day: string) => void
  onPick: (day: string) => void
  onClose: () => void
}) {
  const aimed = useRef<HTMLButtonElement>(null)
  useEffect(() => aimed.current?.focus({ preventScroll: true }), [aim])
  const days = monthDays(aim)

  function onKeyDown(e: KeyboardEvent) {
    let to: string | null = null
    if (e.key in STEPS) to = addDays(aim, STEPS[e.key])
    else if (e.key === 'PageUp') to = addMonths(aim, -1)
    else if (e.key === 'PageDown') to = addMonths(aim, 1)
    else if (e.key === 'Escape') {
      e.stopPropagation()
      onClose()
    } else return
    e.preventDefault()
    if (to) onAim(to)
  }

  return (
    <div role="dialog" aria-label={label} className="w-fit p-3" onKeyDown={onKeyDown}>
      <div className="flex items-center justify-between pb-2">
        <button
          type="button"
          aria-label="Month before"
          onClick={() => onAim(addMonths(aim, -1))}
          className={`${BUTTON} text-arc hover:bg-arc/15`}
        >
          <Icon name="chevron" className="size-4 rotate-90" />
        </button>
        <p aria-live="polite" className="text-sm font-semibold text-glint">
          {formatDay(aim, { month: 'long', year: 'numeric' })}
        </p>
        <button
          type="button"
          aria-label="Month after"
          onClick={() => onAim(addMonths(aim, 1))}
          className={`${BUTTON} text-arc hover:bg-arc/15`}
        >
          <Icon name="chevron" className="size-4 -rotate-90" />
        </button>
      </div>
      <div className="grid grid-cols-7 gap-0.5 text-center">
        {days.slice(0, 7).map((d) => (
          <span key={d} aria-hidden className="py-1 text-xs text-muted">
            {formatDay(d, { weekday: 'narrow' })}
          </span>
        ))}
        {days.map((d) => {
          const other = d.slice(0, 7) !== aim.slice(0, 7)
          return (
            <button
              key={d}
              ref={d === aim ? aimed : undefined}
              type="button"
              tabIndex={d === aim ? 0 : -1}
              aria-label={formatDay(d, { dateStyle: 'full' })}
              aria-pressed={d === value}
              aria-current={d === today ? 'date' : undefined}
              onClick={() => onPick(d)}
              className={`${BUTTON} tabular-nums ${
                d === value
                  ? 'bg-arc font-semibold text-ink shadow-[0_0_16px_var(--color-arc)]'
                  : `hover:bg-arc/20 ${d === today ? 'border border-arc text-glint' : other ? 'text-muted/60' : ''}`
              }`}
            >
              {Number(d.slice(8))}
            </button>
          )
        })}
      </div>
    </div>
  )
}
