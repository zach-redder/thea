'use client'

import { useEffect } from 'react'

import { installServiceWorker } from '@/lib/push'

/** Offline page and notifications. Production only: in development it would sit on top of hot reload. */
export function ServiceWorker() {
  useEffect(() => {
    if (process.env.NODE_ENV !== 'production') return
    installServiceWorker().catch(() => {
      // Private windows and plain http refuse it; the app works without.
    })
  }, [])
  return null
}
