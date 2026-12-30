'use client'

import { audioContext, setAudioSession } from '@/lib/audio-out'
import { loudness } from '@/lib/pcm'

/** Why the microphone didn't open, in words that say what to do. */
export function micProblem(err: unknown): string {
  const name = err instanceof DOMException ? err.name : ''
  if (name === 'NotAllowedError')
    return 'The microphone is blocked. Allow it for this site in your browser settings, then try again.'
  if (name === 'NotFoundError') return 'No microphone found on this device.'
  if (name === 'NotReadableError') return 'Another app is using the microphone.'
  if (!navigator.mediaDevices)
    return 'The microphone only works on THEA’s secure https address, not this one.'
  return 'The microphone didn’t start. Try again.'
}

/** The microphone: open while listening, and fully released (indicator off) when closed. */
export class Mic {
  private stream: MediaStream | null = null
  private source: MediaStreamAudioSourceNode | null = null
  private analyser: AnalyserNode | null = null
  private window = new Float32Array(1024)
  private recorder: MediaRecorder | null = null
  private chunks: Blob[] = []

  async open(): Promise<void> {
    if (this.stream?.getAudioTracks().some((t) => t.readyState === 'live')) return
    this.close()
    setAudioSession('play-and-record')
    const ctx = audioContext() // before the await, while the tap still counts
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    })
    this.source = ctx.createMediaStreamSource(this.stream)
    this.analyser = ctx.createAnalyser()
    this.analyser.fftSize = this.window.length
    this.source.connect(this.analyser)
  }

  level(): number {
    if (!this.analyser) return 0
    this.analyser.getFloatTimeDomainData(this.window)
    return loudness(this.window)
  }

  record(): void {
    if (!this.stream) return
    this.discard()
    const chunks: Blob[] = (this.chunks = [])
    this.recorder = new MediaRecorder(this.stream)
    this.recorder.ondataavailable = (e) => chunks.push(e.data)
    this.recorder.start()
  }

  /**
   * What's been recorded so far, while it keeps going. Null where a recording can't be read until it's
   * finished: WebM can be cut anywhere, Safari's MP4 can't.
   */
  async soFar(): Promise<Blob | null> {
    const { recorder, chunks } = this
    if (!recorder || recorder.state !== 'recording' || !recorder.mimeType.includes('webm'))
      return null
    await new Promise<void>((resolve) => {
      recorder.addEventListener('dataavailable', () => resolve(), { once: true })
      recorder.addEventListener('stop', () => resolve(), { once: true })
      recorder.requestData()
    })
    return new Blob(chunks, { type: recorder.mimeType })
  }

  /** Ends the recording and returns it. */
  finish(): Promise<Blob> {
    const { recorder, chunks } = this
    this.recorder = null
    if (!recorder || recorder.state === 'inactive') return Promise.resolve(new Blob(chunks))
    return new Promise((resolve) => {
      recorder.onstop = () => resolve(new Blob(chunks, { type: recorder.mimeType }))
      recorder.stop()
    })
  }

  discard(): void {
    if (this.recorder && this.recorder.state !== 'inactive') this.recorder.stop()
    this.recorder = null
  }

  close(): void {
    this.discard()
    this.source?.disconnect()
    this.stream?.getTracks().forEach((t) => t.stop())
    this.stream = this.source = this.analyser = null
    setAudioSession('playback')
  }
}
