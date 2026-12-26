import type { Mode, PendingApproval } from '@/lib/api-client'

/** What the microphone button and the line under the orb are worked out from. */
export type Ears = {
  /** This is the app on the PC, where the room microphone is the only one. */
  desktop: boolean
  /** Her mode. Null until it's known. */
  her: Mode | null
  /** The room microphone is open. */
  ears: boolean
  mode: 'off' | 'hold' | 'free'
  orb: 'idle' | 'listening' | 'thinking' | 'speaking'
  hearing: boolean
  activity: string | null
  approvals: PendingApproval[]
}

/** Asleep or off: she doesn't answer until she's woken. */
export const resting = (her: Mode | null) => her === 'asleep' || her === 'off'

export function micButton({ desktop, her, ears, mode }: Ears): { lit: boolean; label: string } {
  if (mode === 'free') return { lit: true, label: 'Stop listening' }
  if (mode === 'hold') return { lit: true, label: 'Let go when you’re done' }
  if (resting(her)) return { lit: false, label: 'Wake THEA and talk' }
  if (!desktop) return { lit: false, label: 'Hold to talk, or tap to talk hands-free' }
  return ears
    ? { lit: true, label: 'The microphone is on. Press to talk right away' }
    : { lit: false, label: 'Turn the microphone on and talk' }
}

/** What she's doing and what you can do about it, in one line. */
export function statusLine(now: Ears): string {
  const { desktop, her, ears, mode, orb, hearing, activity, approvals } = now
  if (approvals.length > 0) return 'Waiting for your yes or no'
  if (orb === 'listening') {
    if (mode === 'hold') return 'Listening. Let go when you’re done'
    return hearing ? 'I’m listening' : 'Go ahead, I’m listening'
  }
  if (orb === 'thinking') return activity ?? 'Thinking'
  if (orb === 'speaking') return 'Tap to interrupt'
  if (her === 'asleep') return 'Asleep. Tap to wake her'
  if (her === 'off') return 'Off. Tap to switch her on'
  const how = desktop && ears ? 'Just talk, or tap' : 'Tap to talk'
  return her === 'private' ? `Private, nothing is remembered. ${how}` : how
}

/** Why talking to her takes her name right now. Null when it doesn't. */
export function needsName(room: {
  listening: boolean
  needsName: 'setting' | 'call' | 'voice' | null
  call: string | null
}): string | null {
  if (!room.listening) return null
  switch (room.needsName) {
    case 'call':
      return `${room.call ?? 'Another app'} has your mic, so say “THEA” first`
    case 'voice':
      return 'I don’t know your voice. Teach me in Settings, or say “THEA” first'
    case 'setting':
      return 'Say “THEA” first. That’s your choice in Settings'
    default:
      return null
  }
}
