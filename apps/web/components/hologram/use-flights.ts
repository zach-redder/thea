'use client'

import { useCallback, useEffect, useRef, useState } from 'react'

import { fly, hits, launch, rests, type Flight } from '@/lib/flight'
import type { Point, Screen, Size } from '@/lib/hologram'

const PUSH = 0.65 // of its speed goes to what it hits
const KEEPS = 0.4

export type Body = { id: string; at: Point; size: Size; /** Can be pushed aside. */ loose: boolean }

/** Keeps in the air what was thrown, until it lies still or is gone. */
export function useFlights(world: {
  bodies: () => Body[]
  screens: Screen[]
  onMove: (id: string, to: Point) => void
  onGone: (id: string) => void
}) {
  const flights = useRef(new Map<string, { flight: Flight; size: Size; hit: Set<string> }>())
  const [flying, setFlying] = useState<ReadonlySet<string>>(new Set())
  const latest = useRef(world)
  useEffect(() => {
    latest.current = world
  })
  const frame = useRef(0)
  const last = useRef(0)

  const next = useRef<(now: number) => void>(() => {})
  useEffect(() => {
    next.current = (now) => {
      const { bodies, screens, onMove, onGone } = latest.current
      const ms = Math.min(40, now - last.current)
      last.current = now
      const all = bodies()
      let changed = false
      for (const [id, it] of [...flights.current]) {
        it.flight = fly(it.flight, it.size, screens, ms)
        onMove(id, it.flight.at)
        if (it.flight.over) {
          flights.current.delete(id)
          changed = true
          if (it.flight.over === 'gone') onGone(id)
          continue
        }
        if (it.flight.leaves) continue
        for (const other of all) {
          if (other.id === id || !other.loose || it.hit.has(other.id)) continue
          if (!hits(it.flight, it.size, other.at, other.size)) continue
          it.hit.add(other.id)
          const { x, y } = it.flight.speed
          const pushed = launch(other.at, { x: x * PUSH, y: y * PUSH }, other.size, screens)
          // Being bumped into is no reason to disappear.
          flights.current.set(other.id, {
            flight: { ...pushed, leaves: false },
            size: other.size,
            hit: new Set([id]),
          })
          it.flight = { ...it.flight, speed: { x: x * KEEPS, y: y * KEEPS } }
          changed = true
        }
      }
      if (changed) setFlying(new Set(flights.current.keys()))
      frame.current = flights.current.size
        ? requestAnimationFrame((later) => next.current(later))
        : 0
    }
    return () => cancelAnimationFrame(frame.current)
  }, [])

  const start = useCallback((id: string, at: Point, speed: Point, size: Size) => {
    const { bodies, screens, onMove, onGone } = latest.current
    let flight = launch(at, speed, size, screens)
    if (matchMedia('(prefers-reduced-motion: reduce)').matches)
      flight = rests(flight, size, screens)
    onMove(id, flight.at)
    if (flight.over) return flight.over === 'gone' ? onGone(id) : undefined
    // What it already lay on top of doesn't get a push.
    const under = bodies().filter((b) => b.id !== id && hits(flight, size, b.at, b.size))
    flights.current.set(id, { flight, size, hit: new Set(under.map((b) => b.id)) })
    setFlying(new Set(flights.current.keys()))
    if (frame.current) return
    last.current = performance.now()
    frame.current = requestAnimationFrame((now) => next.current(now))
  }, [])

  /** Caught in the air. */
  const stop = useCallback((id: string) => {
    if (flights.current.delete(id)) setFlying(new Set(flights.current.keys()))
  }, [])

  return { flying, start, stop }
}
