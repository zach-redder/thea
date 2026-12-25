'use client'

import Link from 'next/link'

import { resting } from '@/lib/ears'
import { useConversation } from '@/lib/conversation'

const LOOK = {
  idle: 'animate-[breathe_5s_ease-in-out_infinite]',
  listening: 'scale-110 ring-4 ring-glint/40',
  thinking: 'animate-[breathe_1.2s_ease-in-out_infinite]',
  speaking: 'animate-[breathe_0.7s_ease-in-out_infinite] ring-4 ring-arc/30',
}

/** THEA, still here on every other page: she keeps talking while you look around, and this shows it. */
export function MiniOrb() {
  const { orb, her } = useConversation()
  return (
    <Link
      href="/"
      aria-label={orb === 'idle' ? 'Talk to THEA' : `Back to THEA, who is ${orb}`}
      className="flex size-11 items-center justify-center rounded-full focus-visible:outline-2 focus-visible:outline-arc"
    >
      <span
        aria-hidden
        className={`size-7 rounded-full bg-radial-[at_35%_30%] from-glint via-arc to-arc/20 shadow-[0_0_18px_var(--color-arc)] transition-all duration-500 ${LOOK[orb]} ${resting(her) && orb === 'idle' ? 'opacity-35' : ''}`}
      />
    </Link>
  )
}
