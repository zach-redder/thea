/**
 * Decides when someone starts and stops talking from the microphone's loudness (0..1).
 * It learns the room's background level, so a fan doesn't count as speech.
 */

const START_MS = 120 // shorter than this is a click or a bump
const END_MS = 800 // long enough for a breath mid-sentence, short enough to feel like a conversation
const SETTLE_MS = 300 // measure the room (and let the "listening" chime pass) before judging anything
const LONGEST_MS = 30_000 // nobody talks this long without a breath: it's a vacuum cleaner
const QUIETEST_SPEECH = 0.015
const ABOVE_ROOM = 2.5

export class VoiceGate {
  speaking = false
  private room = Infinity
  private began: number | null = null
  private startedAt = 0
  private voice = 0 // how loud this person is right now
  private loudSince: number | null = null
  private quietSince: number | null = null

  push(level: number, now: number): 'start' | 'end' | null {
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
      return 'start'
    }
    this.voice = Math.max(level, this.voice * 0.99)
    // A lower bar to keep going than to start, as word endings are soft. It also follows the voice,
    // because phones turn the microphone up in a pause and the room gets louder.
    const quiet = Math.max(threshold * 0.6, this.voice * 0.15)
    if (level >= quiet && now - this.startedAt < LONGEST_MS) {
      this.quietSince = null
      return null
    }
    this.quietSince ??= now
    const tooLong = now - this.startedAt >= LONGEST_MS
    if (now - this.quietSince < END_MS && !tooLong) return null
    if (tooLong) this.room = level // that level is the room, then
    this.speaking = false
    this.loudSince = null
    return 'end'
  }
}
