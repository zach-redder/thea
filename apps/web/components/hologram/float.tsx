'use client'

import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'

import { FOLLOW_MS } from '@/lib/hologram'
import { Icon } from '@/components/icons'
import { useDrag } from '@/components/hologram/use-drag'
import { notch, type Point, type Size } from '@/lib/hologram'

const TILT = 5 // degrees, at the edge
const LEAN = 9 // degrees for every pixel per ms
const MOST_LEAN = 24
const UPRIGHT_MS = 140 // longer than FOLLOW_MS, or it would wobble

const placed = (at: Point | null, scale: number) =>
  `translate(${at?.x ?? 0}px, ${at?.y ?? 0}px) scale(${scale})`

/** Something held in the air: drag it, throw it off the screen to be rid of it, scroll on it to resize it. */
export function Float({
  id,
  at,
  scale,
  carried,
  flying,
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
  /** Thrown, and not at rest yet. */
  flying: boolean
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
  // Held, it goes with the mouse at once; the rest of the hologram hears where it is in bigger steps.
  const heading = useRef<Point>(null)
  const follow = useRef<ReturnType<typeof setTimeout>>(undefined)
  const told = useRef(onMove)
  useEffect(() => {
    told.current = onMove
  })
  const settle = () => {
    clearTimeout(follow.current)
    follow.current = undefined
  }
  useEffect(() => () => clearTimeout(follow.current), [])
  const drag = useDrag({
    at: at ?? { x: 0, y: 0 },
    onHold: (on) => {
      setHeld(on)
      onHold(on)
    },
    onMove: (to) => {
      heading.current = to
      if (box.current) box.current.style.transform = placed(to, scale)
      follow.current ??= setTimeout(() => {
        follow.current = undefined
        if (heading.current) told.current(heading.current)
      }, FOLLOW_MS)
    },
    onDrop: (to, speed) => {
      settle()
      onDrop(to, speed)
    },
    onTap: () => scale < 0.5 && onScale(1),
  })

  // Let go where the last step left it, React sees nothing to change, and it would stay where the mouse was.
  useLayoutEffect(() => {
    if (!held && box.current) box.current.style.transform = placed(at, scale)
  }, [held, at, scale])

  // It has weight: while it moves it leans into the movement, and swings back when that ends.
  const moving = held || carried || flying
  const was = useRef<{ at: Point; ms: number }>(null)
  useLayoutEffect(() => {
    const el = box.current
    const before = was.current
    was.current = at && { at, ms: performance.now() }
    if (!el || !at || !before || !moving) return
    const took = Math.max(8, performance.now() - before.ms)
    const lean = (from: number, to: number) =>
      Math.max(-MOST_LEAN, Math.min(MOST_LEAN, ((to - from) / took) * LEAN)).toFixed(1)
    const set = (x: string, y: string) => {
      el.style.setProperty('--sy', `${x}deg`)
      el.style.setProperty('--sx', `${y}deg`)
    }
    set(lean(before.at.x, at.x), lean(at.y, before.at.y))
    const timer = setTimeout(() => set('0', '0'), UPRIGHT_MS)
    return () => clearTimeout(timer)
  }, [at, moving])

  return (
    <div
      ref={box}
      data-solid
      data-float={id}
      data-held={held || carried || undefined}
      data-flying={flying || undefined}
      data-mini={scale < 0.5 || undefined}
      data-watched={watched || undefined}
      data-leaving={leaving || undefined}
      className="float"
      style={
        {
          '--side': side,
          zIndex: layer || undefined,
          transform: placed(at, scale),
          transformOrigin: '0 0',
          opacity: at ? 1 : 0, // still being measured. Not `visibility`: the chat takes the keyboard meanwhile
        } as CSSProperties
      }
      onPointerEnter={() => watch(true)}
      onPointerLeave={() => watch(false)}
      onWheel={(e) => {
        if ((e.target as Element).closest('[data-still]')) return
        onScale(notch(scale, e.deltaY < 0))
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
