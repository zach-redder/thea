/**
 * Decides when someone starts and stops talking from the microphone's loudness (0..1).
 * It learns the room's background level, so a fan doesn't count as speech.
 */

const START_MS = 120 // shorter than this is a click or a bump
const END_MS = 800 // long enough for a breath mid-sentence, short enough to feel like a conversation
const PAUSE_MS = 250 // longer than the gaps between words: worth finding out what was said so far
const FINISHED_MS = 550 // enough quiet when the words already make a whole sentence
const SETTLE_MS = 300 // measure the room (and let the "listening" chime pass) before judging anything
const LONGEST_MS = 30_000 // nobody talks this long without a breath: it's a vacuum cleaner
const QUIETEST_SPEECH = 0.015
const ABOVE_ROOM = 2.5

export type GateEvent = 'start' | 'pause' | 'resume' | 'end'

/** Whether `quietMs` of silence is enough to answer these words, without waiting for the full pause. */
export function soundsFinished(words: string, quietMs: number): boolean {
  return quietMs >= FINISHED_MS && /[.!?]["'”’]?$/.test(words) && !/(\.\.|…)["'”’]?$/.test(words)
}

export class VoiceGate {
  speaking = false
  private room = Infinity
  private began: number | null = null
  private startedAt = 0
  private voice = 0 // how loud this person is right now
  private loudSince: number | null = null
  private quietSince: number | null = null
  private paused = false

  /** How long it has been quiet since the last word, while someone is still taking their turn. */
  quietFor(now: number): number {
    return this.quietSince === null ? 0 : now - this.quietSince
  }

  push(level: number, now: number): GateEvent | null {
    this.began ??= now
    if (now - this.began < SETTLE_MS) {
      this.room = Math.min(this.room, level)
      return null
    }
    const threshold = Math.max(QUIETEST_SPEECH, this.room * ABOVE_ROOM)
    if (!this.speaking) {
      // Drops to a quieter room at once, rises to a louder one slowly.
      this.room = level < this.room ? level : this.room + (level - this.room) * 0.02
      if (level < threshold) {
        this.loudSince = null
        return null
      }
      this.loudSince ??= now
      if (now - this.loudSince < START_MS) return null
      this.speaking = true
      this.startedAt = now
      this.voice = level
      this.quietSince = null
      this.paused = false
      return 'start'
    }
    this.voice = Math.max(level, this.voice * 0.99)
    // A lower bar to keep going than to start, as word endings are soft. It also follows the voice,
    // because phones turn the microphone up in a pause and the room gets louder.
    const quiet = Math.max(threshold * 0.6, this.voice * 0.15)
    if (level >= quiet && now - this.startedAt < LONGEST_MS) {
      this.quietSince = null
      if (!this.paused) return null
      this.paused = false
      return 'resume'
    }
    this.quietSince ??= now
    const tooLong = now - this.startedAt >= LONGEST_MS
    if (now - this.quietSince < END_MS && !tooLong) {
      if (this.paused || now - this.quietSince < PAUSE_MS) return null
      this.paused = true
      return 'pause'
    }
    if (tooLong) this.room = level // that level is the room, then
    this.speaking = false
    this.loudSince = null
    return 'end'
  }
}
