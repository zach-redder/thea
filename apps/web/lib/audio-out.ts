'use client'

import { decodePcm16, loudness } from '@/lib/pcm'

/** Safari's switch between "play through the speaker" and "record as well". Not in TypeScript's DOM types yet. */
type AudioSession = { type: 'auto' | 'playback' | 'play-and-record' }

export function setAudioSession(type: AudioSession['type']): void {
  const session = (navigator as Navigator & { audioSession?: AudioSession }).audioSession
  if (session) session.type = type
}

let context: AudioContext | null = null

/** One audio context for the page. Call it from a tap first: phones refuse to start audio otherwise. */
export function audioContext(): AudioContext {
  context ??= new AudioContext()
  if (context.state !== 'running') void context.resume().catch(() => {})
  return context
}

/** Plays THEA's voice as it streams in, piece after piece without gaps. */
export class SpeechPlayer {
  private analyser: AnalyserNode | null = null
  private window = new Float32Array(1024)
  private playing = new Set<AudioBufferSourceNode>()
  private nextAt = 0

  enqueue(base64: string, sampleRate: number): void {
    const samples = decodePcm16(base64)
    if (samples.length === 0) return
    const ctx = audioContext()
    if (!this.analyser) {
      this.analyser = ctx.createAnalyser()
      this.analyser.fftSize = this.window.length
      this.analyser.connect(ctx.destination)
    }
    const buffer = ctx.createBuffer(1, samples.length, sampleRate)
    buffer.copyToChannel(samples, 0)
    const source = ctx.createBufferSource()
    source.buffer = buffer
    source.connect(this.analyser)
    // A little head start absorbs network jitter; after that each piece begins where the last one ends.
    const at = Math.max(ctx.currentTime + (this.playing.size ? 0.01 : 0.08), this.nextAt)
    source.start(at)
    this.nextAt = at + buffer.duration
    this.playing.add(source)
    source.onended = () => this.playing.delete(source)
  }

  /** How long until what's added next will be heard, in milliseconds. */
  ahead(): number {
    return context ? Math.max(0, this.nextAt - context.currentTime) * 1000 : 0
  }

  level(): number {
    if (!this.analyser || this.playing.size === 0) return 0
    this.analyser.getFloatTimeDomainData(this.window)
    return loudness(this.window)
  }

  stop(): void {
    for (const source of this.playing) {
      source.onended = null
      source.stop()
    }
    this.playing.clear()
    this.nextAt = 0
  }

  /** Resolves when everything queued has been heard (or was stopped). */
  async finished(): Promise<void> {
    while (this.playing.size > 0) {
      // The browser suspended audio (a call came in, the tab was put away): don't wait for ever.
      if (context?.state !== 'running') return this.stop()
      await new Promise((resolve) => setTimeout(resolve, 60))
    }
  }
}
