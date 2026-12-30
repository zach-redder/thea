'use client'

import { useSyncExternalStore } from 'react'

import { theaApi } from '@/lib/api-client'
import { conversation } from '@/lib/conversation'
import type { Job } from '@/lib/jobs'

const NONE: Job[] = []
let jobs = NONE
let stop: (() => void) | null = null
const listeners = new Set<() => void>()

function know(next: Job[]): void {
  jobs = next
  listeners.forEach((l) => l())
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  if (!stop) {
    let told = false
    stop = conversation.overhear((event) => {
      if (event.type !== 'jobs') return
      told = true
      know(event.jobs)
    })
    theaApi
      .jobs()
      .then((found) => !told && know(found.items))
      .catch(() => {}) // not paired, or she's down; the page says so already
  }
  return () => {
    listeners.delete(listener)
    if (listeners.size > 0) return
    stop?.()
    stop = null
  }
}

/** All of her background jobs, oldest first, as they change. */
export const useJobs = (): Job[] =>
  useSyncExternalStore(
    subscribe,
    () => jobs,
    () => NONE,
  )
