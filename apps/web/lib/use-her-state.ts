'use client'

import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError, theaApi, type Mode, type ModeState } from '@/lib/api-client'
import type { Signals } from '@/lib/her-state'

const MODE_EVERY_MS = 5000
const PARTS_EVERY = 4 // the slower checks run on every 4th round
const MODE_EVENT = 'thea:mode'

/** Tells the light at once, instead of at its next look (a transcript started, for one). */
export const lookAgain = () => window.dispatchEvent(new Event(MODE_EVENT))

/** Watches how she is while the page is in view. Null until the first answer, or without a token. */
export function useHerState(token: string | null | undefined): {
  signals: Signals | null
  switchTo: (mode: Mode) => Promise<void>
} {
  const [signals, setSignals] = useState<Signals | null>(null)
  const parts = useRef({ down: [] as string[], microphone: null as string | null })
  const turn = useRef(0)

  const apply = useCallback((mode: ModeState) => {
    setSignals({ reachable: true, mode: mode.mode, recording: mode.recording, ...parts.current })
  }, [])

  const look = useCallback(
    async (thorough: boolean) => {
      const mine = ++turn.current
      try {
        if (thorough) {
          const [health, room] = await Promise.all([
            theaApi.healthDetailed(),
            theaApi.listening().catch(() => null), // needs the database; health says so better
          ])
          if (mine !== turn.current) return
          parts.current = {
            down: health.dependencies.filter((d) => !d.ok).map((d) => d.name),
            microphone: room?.on ? room.problem : null,
          }
        }
        const mode = await theaApi.mode()
        if (mine === turn.current) apply(mode)
      } catch (err) {
        if (mine !== turn.current) return
        if (err instanceof ApiError && err.status === 401) return setSignals(null)
        setSignals({ reachable: false, mode: null, recording: false, ...parts.current })
      }
    },
    [apply],
  )

  useEffect(() => {
    if (!token) return
    let round = 0
    const next = () => {
      if (document.visibilityState === 'visible') void look(round++ % PARTS_EVERY === 0)
    }
    const now = () => {
      round = 0
      next()
    }
    next()
    const timer = setInterval(next, MODE_EVERY_MS)
    document.addEventListener('visibilitychange', now)
    window.addEventListener(MODE_EVENT, now)
    return () => {
      turn.current += 1
      clearInterval(timer)
      document.removeEventListener('visibilitychange', now)
      window.removeEventListener(MODE_EVENT, now)
    }
  }, [token, look])

  const switchTo = useCallback(
    async (mode: Mode) => {
      const now = await theaApi.setMode(mode)
      turn.current += 1 // an answer from before the switch is out of date
      apply(now)
    },
    [apply],
  )

  return { signals: token ? signals : null, switchTo }
}
