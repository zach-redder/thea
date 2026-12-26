'use client'

import { useEffect, useRef, useState, type CSSProperties } from 'react'

import { Icon } from '@/components/icons'
import { useDrag } from '@/components/hologram/use-drag'
import type { Point, Size } from '@/lib/hologram'

export const SMALLEST = 0.6
export const LARGEST = 2
const TILT = 5 // degrees, at the edge

/** Something held in the air: drag it, throw it off the screen to be rid of it, scroll on it to resize it. */
export function Float({
  id,
  at,
  scale,
  carried,
  side,
  leaving,
  layer,
  onSize,
  onScale,
  onHold,
  onMove,
  onDrop,
  onWatch,
  onClose,
  children,
}: {
  id: string
  at: Point | null
  scale: number
  /** A hand in front of the camera has it. */
  carried: boolean
  side: 1 | -1
  leaving: boolean
  /** Higher lies on top. */
  layer: number
  onSize: (size: Size) => void
  onScale: (scale: number) => void
  onHold: (held: boolean) => void
  onMove: (to: Point) => void
  onDrop: (to: Point, speed: Point) => void
  onWatch: (watched: boolean) => void
  onClose: () => void
  children: React.ReactNode
}) {
  const box = useRef<HTMLDivElement>(null)
  const [held, setHeld] = useState(false)
  const [watched, setWatched] = useState(false)

  const report = useRef(onSize)
  useEffect(() => {
    report.current = onSize
  })
  useEffect(() => {
    if (!box.current) return
    const el = box.current
    const sizes = new ResizeObserver(() =>
      report.current({ width: el.offsetWidth * scale, height: el.offsetHeight * scale }),
    )
    sizes.observe(el)
    return () => sizes.disconnect()
  }, [scale])

  const watch = (on: boolean) => {
    setWatched(on)
    onWatch(on)
  }
  const drag = useDrag({
    at: at ?? { x: 0, y: 0 },
    onHold: (on) => {
      setHeld(on)
      onHold(on)
    },
    onMove,
    onDrop,
  })

  return (
    <div
      ref={box}
      data-solid
      data-float={id}
      data-held={held || carried || undefined}
      data-watched={watched || undefined}
      data-leaving={leaving || undefined}
      className="float"
      style={
        {
          '--side': side,
          zIndex: layer || undefined,
          transform: `translate(${at?.x ?? 0}px, ${at?.y ?? 0}px) scale(${scale})`,
          transformOrigin: '0 0',
          opacity: at ? 1 : 0, // still being measured. Not `visibility`: the chat takes the keyboard meanwhile
        } as CSSProperties
      }
      onPointerEnter={() => watch(true)}
      onPointerLeave={() => watch(false)}
      onWheel={(e) => {
        if ((e.target as Element).closest('[data-still]')) return
        onScale(Math.min(LARGEST, Math.max(SMALLEST, scale * (e.deltaY < 0 ? 1.08 : 1 / 1.08))))
      }}
      onContextMenu={(e) => {
        e.preventDefault()
        onClose()
      }}
      {...drag}
      onPointerMove={(e) => {
        drag.onPointerMove(e)
        // It turns a little towards the pointer. Not while there's something in it to read or type.
        const still = held || (e.target as Element).closest('[data-still]')
        const { left, top, width, height } = e.currentTarget.getBoundingClientRect()
        const turn = (part: number) =>
          still ? '0deg' : `${((part - 0.5) * 2 * TILT).toFixed(1)}deg`
        e.currentTarget.style.setProperty('--ry', turn((e.clientX - left) / width))
        e.currentTarget.style.setProperty('--rx', turn(1 - (e.clientY - top) / height))
      }}
    >
      <div className="lean">
        <div className="haze">
          {children}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className={`absolute -top-2.5 -right-2.5 grid size-7 place-items-center rounded-full border border-arc/60 bg-(--deep) text-glint transition-opacity hover:bg-(--color-line) focus-visible:opacity-100 focus-visible:outline-2 focus-visible:outline-arc ${watched ? 'opacity-100' : 'opacity-0'}`}
          >
            <Icon name="close" className="size-4" />
          </button>
        </div>
      </div>
    </div>
  )
}
