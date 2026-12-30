'use client'

import { useSyncExternalStore } from 'react'

import { apiToken, TOKEN_EVENT } from '@/lib/api-client'

function subscribe(onChange: () => void): () => void {
  const onStorage = (e: StorageEvent) => e.key === apiToken.key && onChange()
  window.addEventListener(TOKEN_EVENT, onChange)
  window.addEventListener('storage', onStorage)
  return () => {
    window.removeEventListener(TOKEN_EVENT, onChange)
    window.removeEventListener('storage', onStorage)
  }
}

/**
 * The paired token, read from localStorage and kept in sync across tabs.
 * `undefined` during server render / before hydration, so pages don't flash "not paired".
 */
export function useApiToken(): string | null | undefined {
  return useSyncExternalStore<string | null | undefined>(subscribe, apiToken.get, () => undefined)
}
