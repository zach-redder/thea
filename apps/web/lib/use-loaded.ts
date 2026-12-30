'use client'

import { useCallback, useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react'

import { ApiError } from '@/lib/api-client'

export type LoadState = 'loading' | 'ready' | 'error' | 'unpaired'

const CHANGED_EVENT = 'thea:changed'
// She may change several things in a row: look once, just after.
const SETTLE_MS = 300

/** Has every page that shows something she keeps look again. */
export const reloadAll = (): void => void window.dispatchEvent(new Event(CHANGED_EVENT))

export const errorText = (err: unknown): string =>
  err instanceof ApiError
    ? err.message
    : 'Couldn’t reach THEA. Check she’s running, then try again.'

/**
 * Loads on mount, whenever `key` changes, and when she changes something, and when the app comes back to the
 * foreground (a PWA can sit open for days). Refetches keep showing the previous data; `busy` says one is under way.
 */
export function useLoaded<T>(
  load: () => Promise<T>,
  key = '',
): {
  data: T | null
  setData: Dispatch<SetStateAction<T | null>>
  state: LoadState
  error: string
  busy: boolean
  reload: () => void
} {
  const [data, setData] = useState<T | null>(null)
  const [state, setState] = useState<LoadState>('loading')
  const [error, setError] = useState('')
  const [settledKey, setSettledKey] = useState<string | null>(null)
  const latest = useRef(0)
  const loader = useRef(load)
  useEffect(() => {
    loader.current = load
  })

  const reload = useCallback(() => {
    const turn = ++latest.current
    loader.current().then(
      (value) => {
        if (turn !== latest.current) return
        setData(value)
        setState('ready')
        setSettledKey(key)
      },
      (err: unknown) => {
        if (turn !== latest.current) return
        setError(errorText(err))
        setState(err instanceof ApiError && err.status === 401 ? 'unpaired' : 'error')
        setSettledKey(key)
      },
    )
  }, [key])

  useEffect(() => {
    reload()
    const onVisible = () => document.visibilityState === 'visible' && reload()
    let settle: ReturnType<typeof setTimeout> | undefined
    const onChanged = () => {
      clearTimeout(settle)
      settle = setTimeout(onVisible, SETTLE_MS)
    }
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener(CHANGED_EVENT, onChanged)
    return () => {
      clearTimeout(settle)
      window.removeEventListener(CHANGED_EVENT, onChanged)
      latest.current += 1 // whatever is still in flight belongs to a page or key that's gone
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [reload])

  return { data, setData, state, error, busy: settledKey !== key, reload }
}
