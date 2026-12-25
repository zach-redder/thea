'use client'

import { useEffect } from 'react'

import { conversation } from '@/lib/conversation'

/** The desktop app's push-to-talk (Ctrl+Alt+Space): it says when the keys go down and come up, from anywhere. */
export function DesktopTalk() {
  useEffect(() => {
    const talk = (event: Event) => {
      const down = (event as CustomEvent<boolean>).detail
      if (!down) void conversation.holdEnd()
      else if (conversation.handsFree()) conversation.endVoice()
      else void conversation.holdStart()
    }
    window.addEventListener('thea:talk', talk)
    return () => window.removeEventListener('thea:talk', talk)
  }, [])
  return null
}
