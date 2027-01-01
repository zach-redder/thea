'use client'

import { useRef } from 'react'

import { speedOf, type Point, type Step } from '@/lib/hologram'

const TAP_PX = 5

/** Takes hold of something with the mouse. A press that doesn't move is a tap. */
export function useDrag({
  at,
  onHold,
  onMove,
  onDrop,
  onTap,
}: {
  at: Point
  onHold: (held: boolean) => void
  onMove: (to: Point) => void
  /** Let go, at this speed (pixels per ms). */
  onDrop: (to: Point, speed: Point) => void
  onTap?: () => void
}) {
  const grip = useRef<{ from: Point; start: Point; moved: boolean; path: Step[] }>(null)

  const place = (e: React.PointerEvent): Point => {
    const { from, start } = grip.current!
    return { x: start.x + e.clientX - from.x, y: start.y + e.clientY - from.y }
  }

  const drop = (e: React.PointerEvent) => {
    const held = grip.current
    if (!held) return
    const to = place(e)
    grip.current = null
    onHold(false)
    if (!held.moved) return onTap?.()
    onDrop(to, speedOf(held.path, [e.timeStamp, to]))
  }

  return {
    onPointerDown: (e: React.PointerEvent) => {
      // Buttons, text fields and what scrolls keep the mouse for themselves.
      const own = (e.target as Element).closest(
        'button, input, textarea, label, a, [data-still], [data-turn]',
      )
      if (e.button !== 0 || (own && own !== e.currentTarget)) return
      e.currentTarget.setPointerCapture(e.pointerId)
      grip.current = {
        from: { x: e.clientX, y: e.clientY },
        start: at,
        moved: false,
        path: [[e.timeStamp, at]],
      }
      onHold(true)
    },
    onPointerMove: (e: React.PointerEvent) => {
      const held = grip.current
      if (!held) return
      const far = Math.hypot(e.clientX - held.from.x, e.clientY - held.from.y)
      if (!held.moved && far < TAP_PX) return
      held.moved = true
      const to = place(e)
      held.path = [...held.path.slice(-12), [e.timeStamp, to]]
      onMove(to)
    },
    onPointerUp: drop,
    onPointerCancel: drop,
  }
}
