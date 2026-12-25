'use client'

import { useEffect, useRef, useState, type CSSProperties } from 'react'

import { Icon } from '@/components/icons'
import { useDrag } from '@/components/hologram/use-drag'
import type { Point, Size } from '@/lib/hologram'

const SMALLEST = 0.6
const LARGEST = 2

/** Something held in the air: drag it, throw it off the screen to be rid of it, scroll on it to resize it. */
export function Float({
  at,
  side,
  leaving,
  onSize,
  onHold,
  onMove,
  onDrop,
  onWatch,
  onClose,
  children,
}: {
  at: Point | null
  side: 1 | -1
  leaving: boolean
  onSize: (size: Size) => void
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
  const [scale, setScale] = useState(1)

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
      data-held={held || undefined}
      data-watched={watched || undefined}
      data-leaving={leaving || undefined}
      className="float"
      style={
        {
          '--side': side,
          transform: `translate(${at?.x ?? 0}px, ${at?.y ?? 0}px) scale(${scale})`,
          transformOrigin: '0 0',
          opacity: at ? 1 : 0, // still being measured. Not `visibility`: the chat takes the keyboard meanwhile
        } as CSSProperties
      }
      onPointerEnter={() => watch(true)}
      onPointerLeave={() => watch(false)}
      onWheel={(e) => {
        if ((e.target as Element).closest('[data-still]')) return
        setScale((s) => Math.min(LARGEST, Math.max(SMALLEST, s * (e.deltaY < 0 ? 1.08 : 1 / 1.08))))
      }}
      onContextMenu={(e) => {
        e.preventDefault()
        onClose()
      }}
      {...drag}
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
