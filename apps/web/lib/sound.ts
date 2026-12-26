'use client'

/**
 * THEA's interface sounds: short synthesized tones (Web Audio), no audio files to load.
 * Quiet by design: they confirm an action happened; they never announce themselves.
 * Muted per device from Settings; nothing plays before the page has had a user gesture.
 */

const MUTE_KEY = 'thea.sound_muted'
export const SOUND_EVENT = 'thea:sound'

export type Cue =
  'listen' | 'confirm' | 'dismiss' | 'remove' | 'attention' | 'triumph' | 'open' | 'close' | 'tick'

// Frequencies (Hz) and timing for each cue: a rising pair reads as "done", falling as "let go".
const CUES: Record<Cue, { notes: number[]; step: number; length: number; gain: number }> = {
  confirm: { notes: [660, 990], step: 0.07, length: 0.22, gain: 0.05 },
  dismiss: { notes: [740, 520], step: 0.08, length: 0.26, gain: 0.04 },
  remove: { notes: [520, 330], step: 0.09, length: 0.32, gain: 0.045 },
  // Three rising notes, a touch louder: "I need you for a second".
  attention: { notes: [587, 880, 1175], step: 0.09, length: 0.3, gain: 0.06 },
  // One soft high note: "go on, I'm listening". Heard often, so it's the quietest.
  listen: { notes: [1175], step: 0, length: 0.16, gain: 0.025 },
  // Something of hers unfolds or folds away, and one step on the wheel: barely there.
  open: { notes: [392, 587, 784], step: 0.035, length: 0.2, gain: 0.02 },
  close: { notes: [587, 392], step: 0.04, length: 0.16, gain: 0.016 },
  tick: { notes: [1568], step: 0, length: 0.05, gain: 0.014 },
  // A new personal best: the confirm pair, carried up an octave.
  triumph: { notes: [660, 990, 1320, 1980], step: 0.08, length: 0.42, gain: 0.05 },
}

let context: AudioContext | null = null

export const soundPrefs = {
  key: MUTE_KEY,
  muted: () => typeof window !== 'undefined' && window.localStorage.getItem(MUTE_KEY) === '1',
  setMuted: (muted: boolean) => {
    if (muted) window.localStorage.setItem(MUTE_KEY, '1')
    else window.localStorage.removeItem(MUTE_KEY)
    window.dispatchEvent(new Event(SOUND_EVENT))
  },
}

export function play(cue: Cue): void {
  if (typeof window === 'undefined' || soundPrefs.muted() || !('AudioContext' in window)) return
  try {
    context ??= new AudioContext()
    const ctx = context
    if (ctx.state === 'suspended') void ctx.resume()
    const { notes, step, length, gain } = CUES[cue]
    const start = ctx.currentTime
    notes.forEach((frequency, i) => {
      const at = start + i * step
      const osc = ctx.createOscillator()
      const env = ctx.createGain()
      osc.type = 'sine'
      osc.frequency.setValueAtTime(frequency, at)
      // Soft attack and a long exponential tail: a glassy "tink", not a beep.
      env.gain.setValueAtTime(0.0001, at)
      env.gain.exponentialRampToValueAtTime(gain, at + 0.015)
      env.gain.exponentialRampToValueAtTime(0.0001, at + length)
      osc.connect(env).connect(ctx.destination)
      osc.start(at)
      osc.stop(at + length + 0.02)
    })
  } catch {
    // Audio is an enhancement; a browser that refuses it just stays silent.
  }
}
