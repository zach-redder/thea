'use client'

import type { CSSProperties } from 'react'

import { Icon, type IconName } from '@/components/icons'
import type { Point } from '@/lib/hologram'
import { OUTER, spot, wedge } from '@/lib/wheel'

export type Option = { icon: IconName; label: string; lit?: boolean; run: () => void }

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
        viewBox={`${-OUTER - 20} ${-OUTER - 20} ${2 * OUTER + 40} ${2 * OUTER + 40}`}
        className="absolute"
        style={{
          left: -OUTER - 20,
          top: -OUTER - 20,
          width: 2 * OUTER + 40,
          height: 2 * OUTER + 40,
        }}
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
          </span>
        )
      })}
      <p role="status" className="wheel-name glow">
        {towards === null ? 'Let go to close' : options[towards].label}
      </p>
    </div>
  )
}
