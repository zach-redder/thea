'use client'

import { memo, useEffect, useRef } from 'react'

import { conversation, type OrbState } from '@/lib/conversation'
import { moodOf, sendsWave } from '@/lib/orb-mood'
import { OrbScene } from '@/lib/orb-scene'

const CALM_MS = 60
// Drifting slowly looks the same at half the steps of a fast screen. Anything livelier gets them all.
const IDLE_MS = 12

/** THEA's face. It moves with real sound: your voice while she listens, hers while she speaks. */
export const Orb = memo(function Orb({
  state,
  className = '',
  calm = false,
  helpers = 0,
  asking = false,
  bare = false,
}: {
  state: OrbState
  className?: string
  /** Always on screen: she moves in fewer steps while nothing is going on. */
  calm?: boolean
  /** Jobs going on in the background. */
  helpers?: number
  /** She needs an answer, or something can't wait. */
  asking?: boolean
  /** For a display behind glass: brighter points, and nothing behind them. */
  bare?: boolean
}) {
  const hostRef = useRef<HTMLSpanElement>(null)
  const glowRef = useRef<HTMLSpanElement>(null)
  const now = useRef({ state, helpers, asking })
  useEffect(() => {
    now.current = { state, helpers, asking }
  }, [state, helpers, asking])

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
    let thinkingSince: number | null = null
    let before = now.current
    if (still.matches) scene.settle()
    if (bare) scene.shine()
    const draw = (time: number) => {
      const { state: mode, helpers, asking } = now.current
      if (mode === 'idle' && !asking && time - last < IDLE_MS) {
        frame = requestAnimationFrame(draw)
        return
      }
      if (!still.matches && sendsWave(before, now.current)) scene.pulse()
      before = now.current
      thinkingSince = mode === 'thinking' ? (thinkingSince ?? time) : null
      // Resting, it doesn't even ask for a frame in between: each one redraws the window, and the hologram's
      // covers every screen. The dashboard rests like that while you're in another window.
      const resting = mode === 'idle' && !asking && (calm || !document.hasFocus())
      if (resting) rest = setTimeout(() => (frame = requestAnimationFrame(draw)), CALM_MS)
      else frame = requestAnimationFrame(draw)
      const seconds = Math.min((time - last) / 1000, resting ? 0.1 : 0.05)
      last = time
      const heard = Math.min(1, conversation.level() * 5)
      // A typed reply has no sound, so she murmurs along instead.
      const voice = mode === 'speaking' && heard < 0.02 ? 0.14 + 0.1 * Math.sin(time / 160) : heard
      scene.frame(
        moodOf({
          state: mode,
          level: voice,
          thinkingFor: thinkingSince === null ? 0 : time - thinkingSince,
          helpers,
          asking,
          hour: new Date().getHours(),
        }),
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
  }, [calm, bare])

  return (
    <span ref={hostRef} aria-hidden className={`relative block aspect-square ${className}`}>
      {!bare && (
        <>
          <span
            ref={glowRef}
            // Not a blur: that's worked out again for every step she makes.
            className="absolute -inset-[10%] rounded-full bg-radial from-arc/25 to-arc/0 to-70%"
          />
          <span className="absolute inset-[34%] rounded-full bg-radial from-arc/60 to-arc/0 to-70%" />
        </>
      )}
    </span>
  )
})
