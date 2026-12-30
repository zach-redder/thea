'use client'

import { useSyncExternalStore } from 'react'

import { theaApi } from '@/lib/api-client'
import { conversation } from '@/lib/conversation'

/** Whether the camera in the room is switched on, and whether it's seeing anything right now (ADR 0035). */
export type EyesNow = { on: boolean; watching: boolean; problem: string | null }

const CLOSED: EyesNow = { on: false, watching: false, problem: null }
let now = CLOSED
let stop: (() => void) | null = null
const listeners = new Set<() => void>()

export function knowEyes({ on, watching, problem }: EyesNow): void {
  if (now.on === on && now.watching === watching && now.problem === problem) return
  now = { on, watching, problem }
  listeners.forEach((l) => l())
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  if (!stop) {
    let told = false
    stop = conversation.overhear((event) => {
      if (event.type !== 'eyes') return
      told = true
      knowEyes(event)
    })
    theaApi
      .eyes()
      .then((found) => !told && knowEyes(found))
      .catch(() => {}) // not paired, or she's down; the page says so already
  }
  return () => {
    listeners.delete(listener)
    if (listeners.size > 0) return
    stop?.()
    stop = null
  }
}

export const useEyes = (): EyesNow =>
  useSyncExternalStore(
    subscribe,
    () => now,
    () => CLOSED,
  )
