'use client'

import Link from 'next/link'
import { useEffect, useRef, useState } from 'react'

import { Orb, type OrbState } from '@/components/orb'
import { ApiError, theaApi } from '@/lib/api-client'
import { useApiToken } from '@/lib/use-api-token'

type Line = { from: 'you' | 'thea'; text: string }

/**
 * Talk screen: push-to-talk + typed chat. Replies stream in as THEA writes them.
 * On load it resumes the current conversation, so a refresh (or another device)
 * picks up where things left off. Hold-to-talk only drives the orb for now;
 * mic audio over the WebSocket comes with the voice pipeline (docs/voice-pipeline.md).
 */
export function TalkPanel() {
  const [orb, setOrb] = useState<OrbState>('idle')
  const [draft, setDraft] = useState('')
  const [lines, setLines] = useState<Line[]>([])
  const [sessionId, setSessionId] = useState<number | undefined>()
  const token = useApiToken()
  const [rejected, setRejected] = useState(false)
  const unpaired = token === null || rejected
  const idleTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    if (!token) return
    let cancelled = false
    theaApi
      .currentSession()
      .then((session) => {
        if (cancelled || !session) return
        setSessionId(session.id)
        setLines(
          session.messages.map((m) => ({
            from: m.role === 'user' ? 'you' : 'thea',
            text: m.content,
          })),
        )
      })
      .catch((err: unknown) => {
        if (!cancelled && err instanceof ApiError && err.status === 401) setRejected(true)
      })
    return () => {
      cancelled = true
    }
  }, [token])

  useEffect(
    () => () => {
      if (idleTimer.current) clearTimeout(idleTimer.current)
    },
    [],
  )

  function appendToLastThea(text: string) {
    setLines((prev) => {
      const last = prev.at(-1)
      if (last?.from !== 'thea') return [...prev, { from: 'thea', text }]
      return [...prev.slice(0, -1), { from: 'thea', text: last.text + text }]
    })
  }

  function replaceLastThea(text: string) {
    setLines((prev) =>
      prev.at(-1)?.from === 'thea'
        ? [...prev.slice(0, -1), { from: 'thea', text }]
        : [...prev, { from: 'thea', text }],
    )
  }

  async function send(event: React.FormEvent) {
    event.preventDefault()
    const message = draft.trim()
    if (!message || orb === 'thinking') return

    setDraft('')
    setLines((prev) => [...prev, { from: 'you', text: message }])
    setOrb('thinking')
    let started = false
    try {
      for await (const ev of theaApi.chatStream({ message, sessionId })) {
        if (ev.type === 'session') setSessionId(ev.sessionId)
        else if (ev.type === 'delta') {
          if (!started) {
            started = true
            setOrb('speaking')
            setLines((prev) => [...prev, { from: 'thea', text: '' }])
          }
          appendToLastThea(ev.text)
        } else if (ev.type === 'done') {
          // The final text is authoritative (deltas may carry extra whitespace).
          if (started) replaceLastThea(ev.reply)
          else setLines((prev) => [...prev, { from: 'thea', text: ev.reply }])
        } else if (ev.type === 'error') {
          if (ev.sessionId) setSessionId(ev.sessionId)
          const text = ev.reply ?? ev.detail
          if (started) replaceLastThea(text)
          else setLines((prev) => [...prev, { from: 'thea', text }])
        }
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) setRejected(true)
      const text = err instanceof ApiError ? err.message : "I can't reach my agent right now."
      setLines((prev) => [...prev, { from: 'thea', text }])
    } finally {
      setOrb('speaking')
      idleTimer.current = setTimeout(() => setOrb('idle'), 1200)
    }
  }

  return (
    <section className="flex flex-1 flex-col items-center gap-8 pt-4 sm:pt-10">
      <Orb state={orb} />

      <button
        type="button"
        onPointerDown={() => setOrb('listening')}
        onPointerUp={() => setOrb('idle')}
        onPointerLeave={() => orb === 'listening' && setOrb('idle')}
        className="min-h-14 rounded-full border border-line bg-panel px-8 text-sm font-semibold text-text transition-colors hover:border-tide focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-tide active:bg-tide/15"
      >
        Hold to talk
      </button>

      {unpaired && (
        <p
          className="max-w-xl rounded-[var(--radius-card)] border border-line bg-panel px-4 py-3 text-sm text-muted"
          role="status"
        >
          This device isn&rsquo;t paired with THEA yet.{' '}
          <Link
            href="/settings"
            className="font-semibold text-ember underline-offset-4 hover:underline"
          >
            Add your token in Settings
          </Link>
          .
        </p>
      )}

      <ol
        className="flex w-full max-w-xl flex-col gap-3"
        aria-label="Conversation"
        aria-live="polite"
      >
        {lines.length === 0 && (
          <li className="text-center text-sm text-muted">
            Say &ldquo;Hey THEA&rdquo;, hold the button, or type below.
          </li>
        )}
        {lines.map((line, i) => (
          <li
            key={i}
            className={`max-w-[85%] whitespace-pre-wrap rounded-[var(--radius-card)] px-4 py-3 text-[15px] leading-relaxed ${
              line.from === 'you'
                ? 'self-end bg-ember/15'
                : 'self-start border border-line bg-panel'
            }`}
          >
            {line.text || <span className="text-muted">…</span>}
          </li>
        ))}
      </ol>

      <form
        onSubmit={send}
        className="sticky bottom-24 mt-auto flex w-full max-w-xl gap-2 sm:bottom-6"
      >
        <label htmlFor="message" className="sr-only">
          Message THEA
        </label>
        <input
          id="message"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Ask THEA anything"
          autoComplete="off"
          className="min-h-12 flex-1 rounded-full border border-line bg-panel px-5 text-text placeholder:text-muted focus-visible:border-ember focus-visible:outline-none"
        />
        <button
          type="submit"
          disabled={orb === 'thinking'}
          className="min-h-12 rounded-full bg-ember px-6 font-semibold text-ink transition-opacity hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ember disabled:opacity-50"
        >
          Send
        </button>
      </form>
    </section>
  )
}
