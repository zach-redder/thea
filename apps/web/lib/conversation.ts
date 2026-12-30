'use client'

import { useSyncExternalStore } from 'react'

import { ApiError, type Mode, type PendingApproval, theaApi } from '@/lib/api-client'
import { audioContext, SpeechPlayer } from '@/lib/audio-out'
import { saying, unsaid } from '@/lib/telling'
import { resting } from '@/lib/ears'
import { lookAgain } from '@/lib/her-state'
import { ELSEWHERE, watch, type LiveEvent } from '@/lib/live'
import { inHologram } from '@/lib/layer'
import { Mic, micProblem } from '@/lib/mic'
import { play } from '@/lib/sound'
import { errorText, reloadAll } from '@/lib/use-loaded'
import { echoes, patience, VoiceGate } from '@/lib/voice-gate'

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
  /** Her mode, as far as it's known here. */
  her: Mode | null
  /** The room microphone is open. */
  ears: boolean
  /** This is the app on the PC: the room microphone does the listening. */
  desktop: boolean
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
  her: null,
  ears: false,
  desktop: false,
}

const READ_ALOUD_KEY = 'thea.read_aloud'
const POLL_MS = 50
// How often to look for what the live connection doesn't carry: words typed on another device.
const CATCH_UP_MS = 4_000
// How often to look at what someone says while she's talking, and how sure to be that it's to her.
const PEEK_MS = 700
const CLEARLY_FOR_HER = 0.8
// Quiet for this long: start a fresh recording, so a sentence never arrives behind minutes of silence.
const TRIM_MS = 8_000
// Nobody has said anything for this long: stop listening rather than leave a microphone open.
const GIVE_UP_MS = 90_000
const SHORTEST_HOLD_MS = 350
// Opening the room microphone takes the voice service a moment.
const ROOM_OPENS_MS = 8_000
// The live connection repeats a stop that was pressed here; by then something new may be playing.
const OWN_STOP_MS = 3_000
const GOODBYE =
  /^(ok(ay)?,? )?(stop( listening)?|that'?s all|good ?bye|bye|never ?mind)(,? thea)?[.!]*$/i

/**
 * The one conversation with THEA on this device: typed, held-button and hands-free. It lives outside
 * React so it carries on while you move between pages.
 */
class ConversationStore {
  private state = INITIAL
  private listeners = new Set<() => void>()
  private audience = new Set<(event: LiveEvent) => void>()
  private mic = new Mic()
  private player = new SpeechPlayer()
  private sessionId: number | undefined
  private nextId = 0
  private loadedFor: string | null = null
  private poll: ReturnType<typeof setInterval> | null = null
  private gate = new VoiceGate()
  /** The microphone is open while she talks, waiting for someone to cut in. */
  private over = false
  private answering = false // the button is held to say yes or no
  /** The conversation in the house, and which of its lines are already here. */
  private elsewhere = ELSEWHERE
  private shown: { question: number; reply: number | null } | null = null
  /** What was said up to the current pause, found out early so she can answer the moment it's over. */
  private guess: { words: Promise<string | null>; known: string | null } | null = null
  private holdStarted = 0
  /** Bumped whenever voice is ended or interrupted, so whatever was in flight knows it's stale. */
  private voiceRun = 0
  private stoppedAt = -Infinity
  private waking: Promise<boolean> | null = null
  private turn: { abort: AbortController; answered: boolean; silenced: boolean } | null = null

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => void this.listeners.delete(listener)
  }
  snapshot = () => this.state

  /** Every live event as it comes in, for what isn't part of the conversation. */
  overhear = (listener: (event: LiveEvent) => void) => {
    this.audience.add(listener)
    return () => void this.audience.delete(listener)
  }

  private set(change: Partial<Conversation>): void {
    this.state = { ...this.state, ...change }
    this.listeners.forEach((l) => l())
  }

  /** How loud it is right now (0..1): the microphone while listening, her voice while she speaks. */
  level = (): number => {
    if (this.state.orb === 'listening') return this.mic.level()
    if (this.state.orb !== 'speaking') return 0
    if (this.turn) return this.player.level()
    // She's talking in the room, so there's no sound here to measure: move like speech does.
    const t = performance.now() / 1000
    return 0.09 + 0.05 * Math.sin(t * 7.3) + 0.04 * Math.sin(t * 12.7 + 1)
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

  know(now: Partial<Pick<Conversation, 'her' | 'ears'>>): void {
    const news = Object.entries(now).some(([k, v]) => this.state[k as keyof typeof now] !== v)
    if (news) this.set(now)
  }

  /** Picks up what was said to her in a room or on another device, while nothing is going on here. */
  follow = (): (() => void) => {
    this.set({ desktop: inDesktopApp() })
    const timer = setInterval(() => void this.catchUp(), CATCH_UP_MS)
    const leave = theaApi.live(this.onLive, () => {
      // Whatever was going on, its end won't be heard about here: catchUp() fetches the rest.
      this.elsewhere = ELSEWHERE
      this.shown = null
      if (this.here()) return
      this.set({ orb: 'idle', hearing: false, activity: null })
    })
    return () => {
      clearInterval(timer)
      leave()
    }
  }

  /** Whether this screen is having a conversation of its own right now. */
  private here = () => this.turn !== null || this.state.mode !== 'off'

  private onLive = (event: LiveEvent): void => {
    this.audience.forEach((l) => l(event))
    if (event.type === 'changed') return reloadAll()
    if (event.type === 'mode') return this.switched(event.mode, event.by)
    if (event.type === 'saying') return saying(event.text, event.inMs)
    if (event.type === 'heard' || (event.type === 'room' && event.state === 'hearing')) unsaid()
    if (event.type === 'stop') {
      if (performance.now() - this.stoppedAt > OWN_STOP_MS) this.silence()
      return
    }
    const before = this.elsewhere
    const now = (this.elsewhere = watch(before, event))
    if (this.here()) {
      this.shown = null
      return // catchUp() adds it once this one is over
    }
    if (event.type === 'remark') {
      this.moveTo(event.sessionId, [])
      this.addLine('thea', event.text)
    }
    if (event.type === 'heard') {
      const unfinished = this.shown?.reply
      if (before.turn && !before.turn.over && unfinished != null)
        this.set({ lines: this.state.lines.filter((l) => l.id !== unfinished) })
      this.shown = { question: this.addLine('you', event.text), reply: null }
    }
    if (event.type === 'session' && this.shown) this.moveTo(event.sessionId, [this.shown.question])
    const reply = now.turn?.reply
    if (this.shown && reply && reply !== before.turn?.reply) {
      if (this.shown.reply === null) this.shown.reply = this.addLine('thea', reply)
      else this.setLine(this.shown.reply, () => reply)
    }
    // The hologram and the dashboard run side by side on the PC: only one of them rings.
    if (event.type === 'approval' && !inHologram()) play('attention')
    this.set({
      orb: now.orb,
      hearing: now.hearing,
      activity: now.activity,
      ...(event.type === 'approval' ||
      event.type === 'tool' ||
      event.type === 'heard' ||
      now.turn?.over !== before.turn?.over
        ? { approvals: now.approvals }
        : {}),
    })
  }

  /** Asleep or off, the dashboard cuts her short; when he told her, she still says good night. */
  private switched(her: Mode, by: string): void {
    this.know({ her })
    lookAgain()
    if (resting(her) && (by === 'dashboard' || !this.turn)) this.endVoice()
  }

  /** A new conversation starts with an empty page, apart from the lines that already belong to it. */
  private moveTo(sessionId: number, keep: number[]): void {
    if (this.sessionId !== undefined && this.sessionId !== sessionId)
      this.set({ lines: this.state.lines.filter((l) => keep.includes(l.id)) })
    this.sessionId = sessionId
  }

  private async catchUp(): Promise<void> {
    const quiet = () => !this.elsewhere.turn || this.elsewhere.turn.over
    const idle = () => !this.here() && quiet()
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
    if (this.state.approvals.length > 0) return void this.answer(message)
    if (this.state.busy) return
    this.hush()
    const speak = readAloud.on()
    if (speak) audioContext()
    if (this.state.mode === 'free') this.stopListening()
    void this.send(message, 'web', speak)
  }

  /** Something is waiting for a yes or no, and these words may be it. */
  private async answer(said: string): Promise<void> {
    const got = await theaApi.answerApproval(said).catch(() => null)
    if (!got?.answer || got.say)
      return this.set({ notice: got?.say ?? 'I’m waiting for a yes or no first.' })
    play(got.answer === 'yes' ? 'confirm' : 'dismiss')
    this.set({ approvals: [], notice: null })
    if (got.answer !== 'no, but') return
    // "No, do this instead": the rest is the next request, once she has dropped this one.
    for (let waited = 0; this.state.busy && waited < 15_000; waited += POLL_MS)
      await new Promise((resolve) => setTimeout(resolve, POLL_MS))
    this.sendTyped(said)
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
            if (this.state.orb !== 'speaking') this.listenOver()
            this.set({ orb: 'speaking' })
            break
          case 'saying':
            if (!turn.silenced) saying(ev.text, this.player.ahead() + ev.inMs)
            break
          case 'speech_failed':
            this.set({ notice: ev.detail })
            break
          case 'tool':
            this.set({
              activity: ev.status === 'running' ? (ev.label ?? 'Working on it') : null,
              ...(ev.status === 'running' ? {} : { approvals: [] }),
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
            if (this.state.mode === 'free' && !this.over) this.listenOver()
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
    if (this.state.mode !== 'free') this.set({ orb: 'idle' })
    else if (resting(this.state.her)) this.endVoice()
    else if (this.poll && this.gate.speaking)
      this.takeTurn() // already saying the next thing
    else this.listen()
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
    if (this.state.approvals.length > 0) return this.holdAnswer()
    if (this.state.busy) return this.state.orb === 'speaking' ? this.interrupt() : undefined
    if (this.state.mode !== 'off') return
    if (this.state.desktop && !this.turn) return this.tap()
    if (resting(this.state.her)) void this.wakeUp()
    this.hush()
    const run = ++this.voiceRun
    this.holdStarted = performance.now()
    this.set({ mode: 'hold', notice: null })
    if (!(await this.openMic(run))) return
    this.mic.record()
    this.set({ orb: 'listening', hearing: true })
    play('listen')
  }

  /** Button down while she waits for a yes or no. */
  private async holdAnswer(): Promise<void> {
    if (this.state.mode !== 'off') return
    if (this.state.desktop) return void theaApi.wakeRoom().catch(() => {})
    const run = ++this.voiceRun
    this.answering = true
    this.set({ mode: 'hold', notice: null })
    if (!(await this.openMic(run))) return
    this.mic.record()
    this.set({ hearing: true })
    play('listen')
  }

  private async answerHeld(): Promise<void> {
    this.answering = false
    this.voiceRun++ // let go while the microphone was still opening: it closes again
    this.set({ mode: 'off', hearing: false })
    const recording = await this.mic.finish()
    this.mic.close()
    const text = recording.size > 0 && (await this.transcribe(recording))
    if (text) await this.answer(text)
  }

  /** Button up. A quick tap means "let's talk" and switches to hands-free. */
  async holdEnd(): Promise<void> {
    if (this.state.mode !== 'hold') return
    if (this.answering) return this.answerHeld()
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
    await this.waking
    if (run !== this.voiceRun) return
    if (text) await this.send(text, 'voice', true)
    else this.set({ orb: 'idle', notice: this.state.notice ?? 'I didn’t catch that.' })
  }

  /** Starts, interrupts or ends hands-free: what tapping the orb does. */
  tap(): void {
    audioContext()
    if (this.state.mode === 'off' && !this.turn) {
      // One THEA per room: the microphone that hears "Hey THEA" does the listening.
      if (this.state.desktop) return void this.talkInRoom()
      if (resting(this.state.her))
        return void this.wakeUp().then((awake) => awake && this.tapHere())
    }
    if (this.state.orb === 'speaking' && !this.turn) return void theaApi.wakeRoom().catch(() => {})
    this.tapHere()
  }

  private wakeUp(): Promise<boolean> {
    this.waking ??= theaApi
      .setMode('active')
      .then(({ mode }) => {
        this.know({ her: mode })
        lookAgain()
        return true
      })
      .catch((err: unknown) => {
        this.set({ notice: errorText(err) })
        return false
      })
      .finally(() => (this.waking = null))
    return this.waking
  }

  /** Has the room microphone listen now, opening it first if it's closed. */
  private async talkInRoom(): Promise<void> {
    this.set({ notice: null })
    const closed = resting(this.state.her) || !this.state.ears
    if (resting(this.state.her) && !(await this.wakeUp())) return
    if (closed) {
      const room = await theaApi.listening().catch(() => null)
      if (room?.room && !room.on) await theaApi.setListening(true).catch(() => {})
    }
    const until = performance.now() + (closed ? ROOM_OPENS_MS : 0)
    for (;;) {
      const heard = await theaApi.wakeRoom().then(
        () => true,
        () => false,
      )
      if (heard) return lookAgain()
      if (performance.now() >= until) break
      await new Promise((resolve) => setTimeout(resolve, 400))
    }
    if (!this.here()) this.tapHere() // no room microphone: this window's own
  }

  private tapHere(): void {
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
    this.over = false
    const gate = (this.gate = new VoiceGate())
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
      if (this.guess?.known) gate.patience = patience(this.guess.known)
      if (event === 'end') return void this.heard()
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

  /** Hands-free, while she talks: someone who clearly speaks to her gets the floor at once. */
  private listenOver(): void {
    if (this.state.mode !== 'free') return
    this.stopListening()
    this.guess = null
    this.over = true
    const gate = (this.gate = new VoiceGate())
    let next = Infinity
    let peeking = false
    this.mic.record()
    this.poll = setInterval(() => {
      const now = performance.now()
      const event = gate.push(this.mic.level(), now)
      if (event === 'start') next = now + PEEK_MS
      if (event === 'pause') this.guessWords()
      if (event === 'resume') this.guess = null
      if (this.guess?.known) gate.patience = patience(this.guess.known)
      if (event === 'end') {
        if (!this.over) return void this.heard()
        next = Infinity
        if (this.state.approvals.length > 0) return void this.answerOver()
        // Too short to have been looked at yet, like "stop".
        void this.isForHer().then((yes) => {
          if (!this.over || !this.poll) return
          if (!yes) return this.mic.record()
          this.takeTurn()
          return this.heard()
        })
        return
      }
      if (!this.over || peeking || now < next || this.state.approvals.length > 0) return
      peeking = true
      next = now + PEEK_MS
      void this.isForHer().then((yes) => {
        peeking = false
        if (yes && this.over && this.poll) this.takeTurn()
      })
    }, POLL_MS)
  }

  /** Hands-free, and what was just said should be a yes or no. */
  private async answerOver(): Promise<void> {
    this.stopListening()
    const run = this.voiceRun
    const text = await this.transcribe(await this.mic.finish())
    if (run !== this.voiceRun || this.state.mode !== 'free') return
    if (text && this.state.approvals.length > 0) await this.answer(text)
    if (this.state.busy && this.state.mode === 'free') this.listenOver()
  }

  private async isForHer(): Promise<boolean> {
    const recording = await this.mic.soFar()
    if (!recording) return false
    const heard = await theaApi.transcribe(recording).catch(() => null)
    const hers = this.state.lines.findLast((l) => l.from === 'thea')?.text ?? ''
    return !!heard?.text && heard.addressed >= CLEARLY_FOR_HER && !echoes(heard.text, hers)
  }

  /** She stops, and what's being said now is the next request. */
  private takeTurn(): void {
    this.over = false
    this.hush()
    this.set({ orb: 'listening', hearing: true })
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
    for (let waited = 0; this.state.busy && waited < 5_000; waited += POLL_MS)
      await new Promise((resolve) => setTimeout(resolve, POLL_MS)) // the reply they cut off is ending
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
    unsaid()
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

  private silence(): void {
    unsaid()
    if (this.turn) this.turn.silenced = true
    this.player.stop()
  }

  async stopTurn(): Promise<void> {
    this.stoppedAt = performance.now()
    this.silence()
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

const inDesktopApp = () => '__THEA_DESKTOP__' in window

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
