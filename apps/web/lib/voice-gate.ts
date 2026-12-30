/**
 * Decides when someone starts and stops talking from the microphone's loudness (0..1).
 * It learns the room's background level, so a fan doesn't count as speech.
 */

const START_MS = 120 // shorter than this is a click or a bump
const PAUSE_MS = 250 // longer than the gaps between words: worth finding out what was said so far
// How much quiet ends a turn: when the words make a sentence, when they're unknown, when they trail off.
const FINISHED_MS = 600
const UNSURE_MS = 900
const TRAILING_OFF_MS = 2000
const SETTLE_MS = 300 // measure the room (and let the "listening" chime pass) before judging anything
const LONGEST_MS = 30_000 // nobody talks this long without a breath: it's a vacuum cleaner
const QUIETEST_SPEECH = 0.015
const ABOVE_ROOM = 2.5

export type GateEvent = 'start' | 'pause' | 'resume' | 'end'

// Nobody ends a request on these, though recognition likes to put a full stop after them.
const UNFINISHED =
  /(\b(and|or|but|so|because|the|a|an|to|of|for|with|from|my|your|his|her|their|our|if|when|while|than|then|like|um+|uh+|er+|i|i'm|i'd|i'll|we|can you|could you|would you|will you|do you|want you|let's|maybe|also|open|play)|[,…\-–—]|\.\.)\W*$/i

/** How much quiet ends the turn, from what was said so far. The same rule as in a room (sentence.py). */
export function patience(words: string | null): number {
  const heard = words?.trim()
  if (!heard) return UNSURE_MS
  if (heard.endsWith('?')) return FINISHED_MS
  if (UNFINISHED.test(heard)) return TRAILING_OFF_MS
  return /[.!]["'”’]?$/.test(heard) ? FINISHED_MS : UNSURE_MS
}

const words = (text: string) => text.toLowerCase().match(/[a-z0-9']+/g) ?? []

/** Whether this is mostly what she is saying herself, coming back through the microphone. */
export function echoes(heard: string, said: string): boolean {
  const hers = new Set(words(said))
  const theirs = words(heard)
  return theirs.length > 0 && theirs.filter((w) => hers.has(w)).length / theirs.length >= 0.65
}

export class VoiceGate {
  speaking = false
  /** Quiet that ends the turn. Whoever learns the words may change it while someone pauses. */
  patience = UNSURE_MS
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
      this.patience = UNSURE_MS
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
      this.patience = UNSURE_MS
      return 'resume'
    }
    this.quietSince ??= now
    const tooLong = now - this.startedAt >= LONGEST_MS
    if (now - this.quietSince < this.patience && !tooLong) {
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
