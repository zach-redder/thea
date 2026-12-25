'use client'

import { useEffect, useRef } from 'react'

import { conversation, type OrbState } from '@/lib/conversation'
import { OrbScene } from '@/lib/orb-scene'

const CALM_MS = 60

/** THEA's face. It moves with real sound: your voice while she listens, hers while she speaks. */
export function Orb({
  state,
  className = '',
  calm = false,
}: {
  state: OrbState
  className?: string
  /** Always on screen: she moves in fewer steps while nothing is going on. */
  calm?: boolean
}) {
  const hostRef = useRef<HTMLSpanElement>(null)
  const glowRef = useRef<HTMLSpanElement>(null)
  const stateRef = useRef(state)
  useEffect(() => {
    stateRef.current = state
  }, [state])

  useEffect(() => {
    // A canvas can only ever give one context, so each mount makes its own.
    const canvas = document.createElement('canvas')
    canvas.className = 'absolute inset-0 size-full'
    const host = hostRef.current
    if (!host) return
    const scene = OrbScene.create(canvas)
    if (!scene) return
    host.appendChild(canvas)

    const resize = new ResizeObserver(() => {
      const density = Math.min(window.devicePixelRatio, 2)
      canvas.width = Math.round(host.clientWidth * density)
      canvas.height = Math.round(host.clientHeight * density)
    })
    resize.observe(host)

    const still = window.matchMedia('(prefers-reduced-motion: reduce)')
    let frame = 0
    let rest: ReturnType<typeof setTimeout> | undefined
    let last = performance.now()
    const draw = (now: number) => {
      const mode = stateRef.current
      // Resting, it doesn't even ask for a frame in between: each one redraws the window, and the hologram's
      // covers every screen. The dashboard rests like that while you're in another window.
      const resting = mode === 'idle' && (calm || !document.hasFocus())
      if (resting) rest = setTimeout(() => (frame = requestAnimationFrame(draw)), CALM_MS)
      else frame = requestAnimationFrame(draw)
      const seconds = Math.min((now - last) / 1000, resting ? 0.1 : 0.05)
      last = now
      const heard = Math.min(1, conversation.level() * 5)
      // A typed reply has no sound, so she murmurs along instead.
      const voice = mode === 'speaking' && heard < 0.02 ? 0.14 + 0.1 * Math.sin(now / 160) : heard
      scene.frame(
        {
          voice: mode === 'listening' ? voice * 0.6 : voice,
          think: mode === 'thinking' ? 1 : 0,
          listen: mode === 'listening' ? 1 : 0,
        },
        // Reduced motion: she still reacts, but nothing drifts or spins by itself.
        still.matches && mode === 'idle' ? 0 : still.matches ? seconds * 0.25 : seconds,
      )
      glowRef.current?.style.setProperty('scale', String(1 + voice * 0.35))
    }
    frame = requestAnimationFrame(draw)
    return () => {
      clearTimeout(rest)
      cancelAnimationFrame(frame)
      resize.disconnect()
      scene.dispose()
      canvas.remove()
    }
  }, [calm])

  return (
    <span ref={hostRef} aria-hidden className={`relative block aspect-square ${className}`}>
      <span
        ref={glowRef}
        // A blur is worked out again for every step she makes; over the whole desktop a gradient has to do.
        className={
          calm
            ? 'absolute -inset-[10%] rounded-full bg-radial from-arc/25 to-arc/0 to-70%'
            : 'absolute inset-[20%] rounded-full bg-arc/30 blur-3xl transition-colors duration-700'
        }
      />
      <span className="absolute inset-[34%] rounded-full bg-radial from-arc/60 to-arc/0 to-70%" />
    </span>
  )
}
