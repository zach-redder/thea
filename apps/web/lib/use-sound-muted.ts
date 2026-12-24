'use client'

import { useSyncExternalStore } from 'react'

import { SOUND_EVENT, soundPrefs } from '@/lib/sound'

function subscribe(onChange: () => void): () => void {
  window.addEventListener(SOUND_EVENT, onChange)
  window.addEventListener('storage', onChange)
  return () => {
    window.removeEventListener(SOUND_EVENT, onChange)
    window.removeEventListener('storage', onChange)
  }
}

/** Whether interface sounds are muted on this device (undefined while rendering on the server). */
export function useSoundMuted(): boolean | undefined {
  return useSyncExternalStore(subscribe, soundPrefs.muted, () => undefined)
}
