'use client'

import { useSyncExternalStore } from 'react'

import { ApiError, type PendingApproval, theaApi } from '@/lib/api-client'
import { audioContext, SpeechPlayer } from '@/lib/audio-out'
import { Mic, micProblem } from '@/lib/mic'
import { play } from '@/lib/sound'
import { soundsFinished, VoiceGate } from '@/lib/voice-gate'

export type OrbState = 'idle' | 'listening' | 'thinking' | 'speaking'
export type Line = { id: number; from: 'you' | 'thea'; text: string }
/** `hold`: recording while a button is down. `free`: she listens, answers, and listens again. */
export type VoiceMode = 'off' | 'hold' | 'free'

export type Conversation = {
  lines: Line[]
  orb: OrbState
  mode: VoiceMode
  /** Someone is being heard right now (hands-free). */
  hearing: boolean
  busy: boolean
  activity: string | null
  approvals: PendingApproval[]
  deciding: string | null
  notice: string | null
  rejected: boolean
}

const INITIAL: Conversation = {
  lines: [],
  orb: 'idle',
  mode: 'off',
  hearing: false,
  busy: false,
  activity: null,
  approvals: [],
  deciding: null,
  notice: null,
  rejected: false,
}

const READ_ALOUD_KEY = 'thea.read_aloud'
const POLL_MS = 50
// How often to look for what was said elsewhere: in a room, or on the phone.
const CATCH_UP_MS = 4_000
// Quiet for this long: start a fresh recording, so a sentence never arrives behind minutes of silence.
const TRIM_MS = 8_000
// Nobody has said anything for this long: stop listening rather than leave a microphone open.
const GIVE_UP_MS = 90_000
const SHORTEST_HOLD_MS = 350
const GOODBYE =
  /^(ok(ay)?,? )?(stop( listening)?|that'?s all|good ?bye|bye|never ?mind)(,? thea)?[.!]*$/i

/**
 * The one conversation with THEA on this device: typed, held-button and hands-free. It lives outside
 * React so it carries on while you move between pages.
 */
class ConversationStore {
  private state = INITIAL
  private listeners = new Set<() => void>()
  private mic = new Mic()
  private player = new SpeechPlayer()
  private sessionId: number | undefined
  private nextId = 0
  private loadedFor: string | null = null
  private poll: ReturnType<typeof setInterval> | null = null
  /** What was said up to the current pause, found out early so she can answer the moment it's over. */
  private guess: { words: Promise<string | null>; known: string | null } | null = null
  private holdStarted = 0
  /** Bumped whenever voice is ended or interrupted, so whatever was in flight knows it's stale. */
  private voiceRun = 0
  private turn: { abort: AbortController; answered: boolean; silenced: boolean } | null = null

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => void this.listeners.delete(listener)
  }
  snapshot = () => this.state

  private set(change: Partial<Conversation>): void {
    this.state = { ...this.state, ...change }
    this.listeners.forEach((l) => l())
  }

  /** How loud it is right now (0..1): the microphone while listening, her voice while she speaks. */
  level = (): number => {
    if (this.state.orb === 'listening') return this.mic.level()
    return this.state.orb === 'speaking' ? this.player.level() : 0
  }

  /** Resumes the current conversation, once per token. */
  load(token: string): void {
    if (this.loadedFor === token) return
    this.loadedFor = token
    this.set({ rejected: false })
    theaApi
      .currentSession()
      .then((session) => {
        if (!session || this.state.lines.length > 0) return
        this.sessionId = session.id
        this.set({
          lines: session.messages.map((m) => ({
            id: this.nextId++,
            from: m.role === 'user' ? 'you' : 'thea',
            text: m.content,
          })),
        })
      })
      .catch((err: unknown) => {
        this.loadedFor = null
        if (err instanceof ApiError && err.status === 401) this.set({ rejected: true })
      })
    // Something may still be waiting from before a reload; answering works from any device.
    theaApi
      .pendingApprovals()
      .then(({ items }) => {
        if (!this.turn) this.set({ approvals: items })
      })
      .catch(() => {})
  }

  /** Picks up what was said to her in a room or on another device, while nothing is going on here. */
  follow = (): (() => void) => {
    const timer = setInterval(() => void this.catchUp(), CATCH_UP_MS)
    return () => clearInterval(timer)
  }

  private async catchUp(): Promise<void> {
    const idle = () => !this.turn && this.state.mode === 'off' && this.state.orb === 'idle'
    if (document.visibilityState !== 'visible' || !this.loadedFor || !idle()) return
    const session = await theaApi.currentSession().catch(() => null)
    if (!session || !idle()) return
    const known = this.state.lines
    const same = session.id === this.sessionId
    const missing = same ? session.messages.slice(known.length) : session.messages
    this.sessionId = session.id
    if (missing.length === 0) return
    // A reply that failed here has a line but no record, so counting alone could misplace the rest.
    const matches = same && known.every((l, i) => l.text === session.messages[i]?.content)
    this.set({
      lines: [
        ...(matches ? known : []),
        ...(matches ? missing : session.messages).map((m) => ({
          id: this.nextId++,
          from: m.role === 'user' ? ('you' as const) : ('thea' as const),
          text: m.content,
        })),
      ],
    })
  }

  // --- typed

  sendTyped(message: string): void {
    if (this.state.busy) return
    this.hush()
    const speak = readAloud.on()
    if (speak) audioContext()
    if (this.state.mode === 'free') this.stopListening()
    void this.send(message, 'web', speak)
  }

  private addLine(from: Line['from'], text: string): number {
    const id = this.nextId++
    this.set({ lines: [...this.state.lines, { id, from, text }] })
    return id
  }

  private setLine(id: number, text: (before: string) => string): void {
    this.set({
      lines: this.state.lines.map((l) => (l.id === id ? { ...l, text: text(l.text) } : l)),
    })
  }

  private async send(message: string, channel: 'web' | 'voice', speak: boolean): Promise<void> {
    if (this.state.busy) return
    const turn = (this.turn = { abort: new AbortController(), answered: false, silenced: false })
    this.addLine('you', message)
    this.set({ orb: 'thinking', busy: true, notice: null })
    let reply: number | null = null
    const write = (text: (before: string) => string) => {
      if (reply === null) reply = this.addLine('thea', text(''))
      else this.setLine(reply, text)
    }
    try {
      const events = theaApi.chatStream(
        { message, sessionId: this.sessionId, channel, speak },
        turn.abort.signal,
      )
      for await (const ev of events) {
        switch (ev.type) {
          case 'session':
            this.sessionId = ev.sessionId
            break
          case 'delta':
            if (!speak) this.set({ orb: 'speaking' })
            write((before) => before + ev.text)
            break
          case 'audio':
            if (turn.silenced) break
            this.player.enqueue(ev.data, ev.sampleRate)
            this.set({ orb: 'speaking' })
            break
          case 'speech_failed':
            this.set({ notice: ev.detail })
            break
          case 'tool':
            this.set({
              activity: ev.status === 'running' ? (ev.label ?? 'Working on it') : null,
            })
            break
          case 'approval':
            this.set({
              approvals: [
                ...this.state.approvals.filter((a) => a.approvalId !== ev.approvalId),
                ev,
              ],
            })
            play('attention')
            break
          case 'done':
            // The final text is the record; the pieces may carry extra whitespace.
            write(() => ev.reply)
            this.answered(turn)
            break
          case 'error':
            if (ev.sessionId) this.sessionId = ev.sessionId
            write(() => ev.reply ?? ev.detail)
            this.answered(turn)
        }
      }
    } catch (err) {
      if (!turn.abort.signal.aborted) {
        if (err instanceof ApiError && err.status === 401) this.set({ rejected: true })
        write((before) =>
          [before, err instanceof ApiError ? err.message : 'I can’t reach my agent right now.']
            .filter(Boolean)
            .join('\n\n'),
        )
      }
    }
    this.answered(turn)
    if (!turn.silenced) await this.player.finished()
    if (this.turn !== turn) return // interrupted, and something newer has taken over
    this.turn = null
    if (this.state.mode === 'free') this.listen()
    else this.set({ orb: 'idle' })
  }

  /** The written reply is complete, though she may still be saying it. */
  private answered(turn: NonNullable<typeof this.turn>): void {
    if (turn.answered) return
    turn.answered = true
    // Anything this turn asked about is settled once it ends (approved, declined or timed out).
    if (this.turn === turn) this.set({ busy: false, activity: null, approvals: [] })
  }

  // --- voice

  handsFree(): boolean {
    return this.state.mode === 'free'
  }

  /** Button down. */
  async holdStart(): Promise<void> {
    if (this.state.busy) return this.state.orb === 'speaking' ? this.interrupt() : undefined
    if (this.state.mode !== 'off') return
    this.hush()
    const run = ++this.voiceRun
    this.holdStarted = performance.now()
    this.set({ mode: 'hold', notice: null })
    if (!(await this.openMic(run))) return
    this.mic.record()
    this.set({ orb: 'listening', hearing: true })
    play('listen')
  }

  /** Button up. A quick tap means "let's talk" and switches to hands-free. */
  async holdEnd(): Promise<void> {
    if (this.state.mode !== 'hold') return
    if (performance.now() - this.holdStarted < SHORTEST_HOLD_MS) {
      this.set({ mode: 'free', hearing: false })
      if (this.state.orb === 'listening') this.listen()
      return // otherwise the microphone is still opening; openMic starts listening when it has
    }
    if (this.state.orb !== 'listening') {
      // Let go while the browser was still asking for permission.
      this.endVoice()
      this.set({ notice: 'The microphone is ready now. Hold to talk.' })
      return
    }
    this.set({ mode: 'off', orb: 'thinking', hearing: false })
    const run = this.voiceRun
    const recording = await this.mic.finish()
    this.mic.close()
    const text = await this.transcribe(recording)
    if (run !== this.voiceRun) return
    if (text) await this.send(text, 'voice', true)
    else this.set({ orb: 'idle', notice: this.state.notice ?? 'I didn’t catch that.' })
  }

  /** Starts, interrupts or ends hands-free: what tapping the orb does. */
  tap(): void {
    audioContext()
    if (this.state.orb === 'speaking') return this.interrupt()
    if (this.state.mode === 'free') return this.endVoice()
    if (this.state.mode === 'off' && !this.state.busy) void this.startFree()
  }

  private async startFree(): Promise<void> {
    const run = ++this.voiceRun
    this.set({ mode: 'free', notice: null })
    await this.openMic(run) // which starts listening
  }

  private async openMic(run: number): Promise<boolean> {
    try {
      await this.mic.open()
    } catch (err) {
      if (run === this.voiceRun) {
        this.endVoice()
        this.set({ notice: micProblem(err) })
      }
      return false
    }
    if (run === this.voiceRun) {
      if (this.state.mode !== 'free') return true
      this.listen()
      return false
    }
    if (this.state.mode === 'off') this.mic.close()
    return false
  }

  /** Hands-free: wait for a sentence, answer it, and come back here. */
  private listen(): void {
    this.stopListening()
    this.guess = null
    const gate = new VoiceGate()
    let since = performance.now()
    let quietSince = since
    this.mic.record()
    this.set({ orb: 'listening', hearing: false })
    play('listen')
    this.poll = setInterval(() => {
      const now = performance.now()
      const event = gate.push(this.mic.level(), now)
      if (event === 'start') this.set({ hearing: true })
      if (event === 'pause') this.guessWords()
      if (event === 'resume') this.guess = null
      const words = this.guess?.known
      if (event === 'end' || (words && soundsFinished(words, gate.quietFor(now))))
        return void this.heard()
      if (gate.speaking) quietSince = since = now
      else if (now - quietSince > GIVE_UP_MS) {
        this.endVoice()
        play('dismiss')
      } else if (now - since > TRIM_MS && this.mic.level() < 0.01) {
        since = now
        this.mic.record()
      }
    }, POLL_MS)
  }

  private stopListening(): void {
    if (this.poll) clearInterval(this.poll)
    this.poll = null
  }

  private guessWords(): void {
    const guess: NonNullable<typeof this.guess> = {
      known: null,
      words: this.mic.soFar().then(async (recording) => {
        if (!recording || this.guess !== guess) return null
        // Only a head start: if it fails, the whole recording is sent as usual and says why.
        const text = await theaApi.transcribe(recording).then(
          (r) => r.text.trim(),
          () => null,
        )
        return (guess.known = text)
      }),
    }
    this.guess = guess
  }

  private async heard(): Promise<void> {
    this.stopListening()
    const run = this.voiceRun
    this.set({ orb: 'thinking', hearing: false })
    const guess = this.guess
    this.guess = null
    const recording = await this.mic.finish()
    const text = (await guess?.words) || (await this.transcribe(recording))
    if (run !== this.voiceRun || this.state.mode !== 'free') return
    if (text === null) return this.endVoice() // she can't hear: the notice says why
    if (!text) return this.listen()
    if (GOODBYE.test(text)) {
      this.endVoice()
      return play('dismiss')
    }
    await this.send(text, 'voice', true)
  }

  /** The words, '' when nobody spoke, or null (with a notice) when it couldn't be done. */
  private async transcribe(recording: Blob): Promise<string | null> {
    try {
      return (await theaApi.transcribe(recording)).text.trim()
    } catch (err) {
      this.set({
        notice: err instanceof ApiError ? err.message : 'I can’t reach my agent right now.',
      })
      return null
    }
  }

  /** Stops her mid-sentence. In hands-free she goes straight back to listening. */
  interrupt(): void {
    this.hush()
    // Still writing: send() picks up from here once the agent has actually stopped.
    if (this.state.busy) return this.set({ orb: 'thinking' })
    if (this.state.mode === 'free') this.listen()
    else this.set({ orb: 'idle' })
  }

  /** Silences her; a reply that's still being written is stopped too. */
  private hush(): void {
    this.player.stop()
    const turn = this.turn
    if (!turn) return
    turn.silenced = true
    if (turn.answered) {
      turn.abort.abort() // only audio was left, and unheard audio still costs credits
      this.turn = null
    } else void this.stopTurn()
  }

  endVoice(): void {
    this.voiceRun++
    this.stopListening()
    this.hush()
    this.mic.close()
    this.set({ mode: 'off', hearing: false, orb: this.state.busy ? 'thinking' : 'idle' })
  }

  // --- control

  async stopTurn(): Promise<void> {
    if (this.turn) this.turn.silenced = true
    this.player.stop()
    try {
      await theaApi.stop()
      play('dismiss')
    } catch {
      // If the agent is unreachable the turn is failing anyway.
    }
    this.set({ approvals: [] })
  }

  async decide(approval: PendingApproval, approved: boolean): Promise<void> {
    this.set({ deciding: approval.approvalId })
    try {
      await theaApi.resolveApproval(approval.approvalId, approved)
      play(approved ? 'confirm' : 'dismiss')
    } catch {
      // 404/409: it already expired or was answered elsewhere; either way it's no longer pending.
    }
    this.set({
      deciding: null,
      approvals: this.state.approvals.filter((a) => a.approvalId !== approval.approvalId),
    })
  }
}

export const conversation = new ConversationStore()

export function useConversation(): Conversation {
  return useSyncExternalStore(conversation.subscribe, conversation.snapshot, () => INITIAL)
}

const PREF_EVENT = 'thea:read_aloud'

/** Whether typed messages get a spoken answer too. Spoken ones always do. */
export const readAloud = {
  on: () => typeof window !== 'undefined' && window.localStorage.getItem(READ_ALOUD_KEY) === '1',
  set: (on: boolean) => {
    if (on) window.localStorage.setItem(READ_ALOUD_KEY, '1')
    else window.localStorage.removeItem(READ_ALOUD_KEY)
    window.dispatchEvent(new Event(PREF_EVENT))
  },
}

function subscribeReadAloud(onChange: () => void): () => void {
  window.addEventListener(PREF_EVENT, onChange)
  window.addEventListener('storage', onChange)
  return () => {
    window.removeEventListener(PREF_EVENT, onChange)
    window.removeEventListener('storage', onChange)
  }
}

export function useReadAloud(): boolean {
  return useSyncExternalStore(subscribeReadAloud, readAloud.on, () => false)
}
