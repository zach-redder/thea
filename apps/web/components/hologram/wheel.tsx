'use client'

import type { CSSProperties } from 'react'

import { Icon, type IconName } from '@/components/icons'
import type { Point } from '@/lib/hologram'
import { INNER, OUTER, spot, wedge } from '@/lib/wheel'

export type Option = {
  icon: IconName
  label: string
  /** How it stands with it right now, in a few words. */
  hint?: string
  /** How many are waiting. */
  count?: number
  lit?: boolean
  run: () => void
}

const EDGE = 26 // room around the ring for what's drawn outside it
const SIZE = 2 * (OUTER + EDGE)

/** The options around her while the middle mouse button is held. `aim` is where it points; letting go picks that. */
export function Wheel({
  at,
  options,
  aim,
  picked,
}: {
  at: Point
  options: Option[]
  aim: number | null
  /** It has been let go: this one was chosen, and it all folds away. */
  picked: number | null | undefined
}) {
  const done = picked !== undefined
  const towards = picked ?? aim
  return (
    <div
      className="wheel"
      data-done={done || undefined}
      style={{ transform: `translate(${at.x}px, ${at.y}px)` }}
    >
      <span aria-hidden className="wheel-shade" />
      <svg
        viewBox={`${-SIZE / 2} ${-SIZE / 2} ${SIZE} ${SIZE}`}
        className="absolute"
        style={{ left: -SIZE / 2, top: -SIZE / 2, width: SIZE, height: SIZE }}
        aria-hidden
      >
        {options.map((o, i) => (
          <path
            key={i}
            d={wedge(i, options.length)}
            className="piece"
            data-aim={i === towards || undefined}
            data-lit={o.lit || undefined}
            style={{ animationDelay: `${i * 18}ms` }}
          />
        ))}
        {towards !== null && (
          <path
            key={towards}
            d={wedge(towards, options.length, OUTER + 17, OUTER + 21)}
            className="beacon"
          />
        )}
        <circle
          r={INNER - 9}
          pathLength={360}
          strokeWidth="1.5"
          strokeDasharray="50 22 8 22 96 42 8 112"
          className="turn fill-none stroke-arc/60"
          style={{ '--turn': '26s' } as CSSProperties}
        />
        <circle r={OUTER + 11} pathLength={1} className="draw fill-none stroke-arc/60" />
        <circle
          r={OUTER + 11}
          strokeWidth="6"
          strokeDasharray="1 7"
          className="fill-none stroke-arc/40"
        />
      </svg>
      {options.map((o, i) => {
        const { x, y } = spot(i, options.length)
        return (
          <span
            key={i}
            className="option"
            data-aim={i === towards || undefined}
            style={
              {
                left: x,
                top: y,
                '--x': `${x}px`,
                '--y': `${y}px`,
                animationDelay: `${40 + i * 18}ms`,
              } as CSSProperties
            }
          >
            <Icon name={o.icon} className="size-7" />
            {Boolean(o.count) && <span className="option-count">{o.count}</span>}
          </span>
        )
      })}
      <p role="status" className="wheel-name glow">
        {towards === null ? 'Let go to close' : options[towards].label}
        {towards !== null && options[towards].hint && (
          <span className="wheel-hint">{options[towards].hint}</span>
        )}
      </p>
    </div>
  )
}
