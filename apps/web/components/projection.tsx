'use client'

import Link from 'next/link'
import { useEffect, useState, useSyncExternalStore } from 'react'

import { Orb } from '@/components/orb'
import { resting } from '@/lib/ears'
import { useConversation } from '@/lib/conversation'
import { faces, layoutFrom, LAYOUTS } from '@/lib/projection'
import { useApiToken } from '@/lib/use-api-token'

const CONTROLS_MS = 4000

const onHash = (changed: () => void) => {
  window.addEventListener('hashchange', changed)
  return () => window.removeEventListener('hashchange', changed)
}

/** Keeps the screen on while this page is in front. */
function useAwake() {
  useEffect(() => {
    let lock: WakeLockSentinel | undefined
    let over = false
    const hold = async () => {
      if (document.visibilityState !== 'visible') return
      try {
        lock = await navigator.wakeLock?.request('screen')
        if (over) void lock?.release()
      } catch {
        // Low battery, or a browser without it: the screen's own setting decides then.
      }
    }
    void hold()
    document.addEventListener('visibilitychange', hold)
    return () => {
      over = true
      document.removeEventListener('visibilitychange', hold)
      void lock?.release()
    }
  }, [])
}

/** The whole screen is hers. A tap brings up the few controls, which leave by themselves. */
export function Projection() {
  const { orb, her, approvals } = useConversation()
  const token = useApiToken()
  const layout = useSyncExternalStore(
    onHash,
    () => layoutFrom(location.hash),
    () => 'plain' as const,
  )
  const [touched, setTouched] = useState(1)
  const [shown, setShown] = useState(true)
  useAwake()

  useEffect(() => {
    const timer = setTimeout(() => setShown(false), CONTROLS_MS)
    return () => clearTimeout(timer)
  }, [touched])

  const touch = () => {
    setTouched((n) => n + 1)
    setShown(true)
  }
  const controls = shown || token === null

  return (
    // Real black, not the app's: glass shows every bit of light.
    <div
      className={`fixed inset-0 z-50 bg-black ${controls ? '' : 'cursor-none'}`}
      onPointerMove={touch}
      onPointerDown={touch}
      onFocus={touch}
    >
      <h1 className="sr-only">THEA</h1>
      <div className="absolute top-1/2 left-1/2 size-[100vmin] -translate-1/2">
        {faces(layout).map(({ left, top, size, transform }) => (
          <span
            key={transform}
            className="absolute -translate-1/2"
            style={{ left: `${left}%`, top: `${top}%`, width: `${size}%` }}
          >
            <span className="block" style={{ transform }}>
              <Orb
                bare
                state={orb}
                asking={approvals.length > 0}
                className={`w-full transition-opacity duration-1000 ${resting(her) && orb === 'idle' ? 'opacity-35' : ''}`}
              />
            </span>
          </span>
        ))}
      </div>
      <div
        className={`absolute inset-x-0 bottom-0 flex flex-wrap items-center justify-center gap-2 p-6 transition-opacity duration-500 ${controls ? '' : 'pointer-events-none opacity-0'}`}
      >
        {token === null ? (
          <p className="text-muted">
            This screen isn&rsquo;t paired with THEA yet.{' '}
            <Link href="/settings" className="font-semibold text-arc hover:underline">
              Pair it in Settings
            </Link>
          </p>
        ) : (
          <>
            {LAYOUTS.map(({ name, label }) => (
              <button
                key={name}
                type="button"
                aria-pressed={layout === name}
                onClick={() => (location.hash = name)}
                className="min-h-11 rounded-full border border-line px-5 text-sm text-muted transition-colors hover:text-text focus-visible:outline-2 focus-visible:outline-arc aria-pressed:border-arc aria-pressed:text-text"
              >
                {label}
              </button>
            ))}
            <button
              type="button"
              onClick={() =>
                void (
                  document.fullscreenElement
                    ? document.exitFullscreen()
                    : document.documentElement.requestFullscreen?.()
                )?.catch(() => {})
              }
              className="min-h-11 rounded-full border border-line px-5 text-sm text-muted transition-colors hover:text-text focus-visible:outline-2 focus-visible:outline-arc"
            >
              Full screen
            </button>
            <Link
              href="/"
              className="flex min-h-11 items-center px-3 text-sm text-muted hover:text-text focus-visible:outline-2 focus-visible:outline-arc"
            >
              Back
            </Link>
          </>
        )}
      </div>
    </div>
  )
}
