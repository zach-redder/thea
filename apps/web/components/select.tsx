'use client'

import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'

import { Icon } from '@/components/icons'
import { Popup } from '@/components/popup'
import { move, typed } from '@/lib/select'

const TYPING_MS = 700
const OPENS = ['ArrowDown', 'ArrowUp', 'Enter', ' ']

/** A list to pick one from: every dropdown in THEA. The arrow keys, Home, End and typing work as in any other. */
export function Select<T extends string>({
  id,
  label,
  value,
  options,
  onChange,
  disabled = false,
  className = '',
}: {
  id?: string
  /** For screen readers, when no `<label htmlFor>` names it. */
  label?: string
  value: T
  options: readonly { value: T; label: string }[]
  onChange: (value: T) => void
  disabled?: boolean
  className?: string
}) {
  const list = useId()
  const button = useRef<HTMLButtonElement>(null)
  const aimed = useRef<HTMLLIElement>(null)
  const typing = useRef({ text: '', at: 0 })
  const [open, setOpen] = useState(false)
  const chosen = Math.max(
    0,
    options.findIndex((o) => o.value === value),
  )
  const [aim, setAim] = useState(chosen)

  useEffect(() => {
    if (open) aimed.current?.scrollIntoView({ block: 'nearest' })
  }, [open, aim])

  function show() {
    setAim(chosen)
    setOpen(true)
  }

  function pick(i: number) {
    setOpen(false)
    if (options[i].value !== value) onChange(options[i].value)
  }

  function onKeyDown(e: KeyboardEvent) {
    if (e.ctrlKey || e.metaKey || e.altKey) return
    if (!open && OPENS.includes(e.key)) {
      e.preventDefault()
      return show()
    }
    if (open && e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation() // closes the list, not the form around it
      return setOpen(false)
    }
    if (open && e.key === 'Tab') return pick(aim)
    const word = typing.current
    const goesOn = e.timeStamp - word.at < TYPING_MS && word.text !== ''
    if (open && (e.key === 'Enter' || (e.key === ' ' && !goesOn))) {
      e.preventDefault()
      return pick(aim)
    }
    let to = open ? move(e.key, aim, options.length) : null
    if (to === null && e.key.length === 1) {
      typing.current = { text: (goesOn ? word.text : '') + e.key, at: e.timeStamp }
      to = typed(
        typing.current.text,
        open ? aim : chosen,
        options.map((o) => o.label),
      )
    }
    if (to === null) return
    e.preventDefault()
    if (open) setAim(to)
    else pick(to)
  }

  return (
    <>
      <button
        ref={button}
        id={id}
        type="button"
        role="combobox"
        aria-label={label && `${label}: ${options[chosen]?.label ?? ''}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? list : undefined}
        aria-activedescendant={open ? `${list}-${aim}` : undefined}
        disabled={disabled}
        onClick={() => (open ? setOpen(false) : show())}
        onKeyDown={onKeyDown}
        onBlur={() => setOpen(false)}
        className={`control-box justify-between ${className}`}
      >
        <span className="truncate">{options[chosen]?.label}</span>
        <Icon
          name="chevron"
          className={`size-4 shrink-0 text-arc transition-transform duration-200 ${open ? 'rotate-180' : ''}`}
        />
      </button>
      {open && (
        <Popup anchor={button} onClose={() => setOpen(false)}>
          {/* The button keeps the focus, so a press in here mustn't take it. */}
          <ul
            id={list}
            role="listbox"
            aria-label={label}
            className="flex flex-col p-1.5"
            onPointerDown={(e) => e.preventDefault()}
            onMouseDown={(e) => e.preventDefault()}
          >
            {options.map((o, i) => (
              <li
                key={o.value}
                ref={i === aim ? aimed : undefined}
                id={`${list}-${i}`}
                role="option"
                aria-selected={i === chosen}
                data-aim={i === aim || undefined}
                onPointerMove={() => setAim(i)}
                onClick={(e) => {
                  e.preventDefault() // inside a label it would press the button again
                  pick(i)
                }}
                className="popup-option"
              >
                {o.label}
                {i === chosen && <Icon name="check" className="size-4 shrink-0 text-arc" />}
              </li>
            ))}
          </ul>
        </Popup>
      )}
    </>
  )
}
