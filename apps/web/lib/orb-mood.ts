import type { OrbMood } from './orb-scene.ts'

const HARD_MS = 6_000 // from here on it's plainly not a simple question
const TIRED_FROM = 23
const TIRED_UNTIL = 6

type Doing = { state: 'idle' | 'listening' | 'thinking' | 'speaking'; asking: boolean }

/** Whether something begins that deserves a wave of light: she listens, speaks, or needs him. */
export const sendsWave = (before: Doing, now: Doing): boolean =>
  (now.asking && !before.asking) ||
  (now.state !== before.state && (now.state === 'listening' || now.state === 'speaking'))

/** What her face shows of what's going on. */
export function moodOf(now: {
  state: 'idle' | 'listening' | 'thinking' | 'speaking'
  /** How loud it is, 0 to 1. */
  level: number
  thinkingFor: number
  /** Jobs going on in the background. */
  helpers: number
  /** She's waiting for a yes or no, or something can't wait. */
  asking: boolean
  hour: number
}): OrbMood {
  const { state, level, asking, hour } = now
  const late = hour >= TIRED_FROM || hour < TIRED_UNTIL
  return {
    voice: state === 'listening' ? level * 0.6 : level,
    think:
      state === 'thinking'
        ? 1 + 0.8 * Math.min(1, Math.max(0, now.thinkingFor - 1_000) / HARD_MS)
        : now.helpers
          ? 0.35
          : 0,
    listen: state === 'listening' ? 1 : 0,
    alert: asking ? 1 : 0,
    tired: !late || asking ? 0 : state === 'idle' ? 1 : 0.45,
  }
}
