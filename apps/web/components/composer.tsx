'use client'

import { useState } from 'react'

import { Icon } from '@/components/icons'
import { micButton } from '@/lib/ears'
import { conversation, readAloud, useReadAloud, type Conversation } from '@/lib/conversation'

const ROUND =
  'grid size-12 shrink-0 place-items-center rounded-full transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40'

/** Type to her, hold the microphone to talk, or tap it to keep talking hands-free. */
export function Composer({
  talk,
  disabled,
  autoFocus = false,
}: {
  talk: Conversation
  disabled: boolean
  autoFocus?: boolean
}) {
  const [draft, setDraft] = useState('')
  const aloud = useReadAloud()
  // She can be stopped as long as she's at it, in the room too.
  const asked = talk.approvals.length > 0 // a typed yes or no is the answer
  const working =
    (talk.busy && !(asked && draft.trim())) ||
    (!draft.trim() && ['thinking', 'speaking'].includes(talk.orb))

  function send(event: React.FormEvent) {
    event.preventDefault()
    const message = draft.trim()
    if (!message || (talk.busy && !asked)) return
    setDraft('')
    conversation.sendTyped(message)
  }

  return (
    <form onSubmit={send} className="flex items-center gap-2">
      <MicButton talk={talk} disabled={disabled} />
      <div className="flex min-h-12 min-w-0 flex-1 items-center rounded-full border border-line bg-panel transition-colors focus-within:border-arc">
        <label htmlFor="message" className="sr-only">
          Message THEA
        </label>
        <input
          id="message"
          autoFocus={autoFocus}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder={asked ? 'Yes or no?' : 'Ask THEA anything'}
          autoComplete="off"
          enterKeyHint="send"
          className="min-h-12 min-w-0 flex-1 bg-transparent pl-5 text-base placeholder:text-muted focus-visible:outline-none"
        />
        <button
          type="button"
          onClick={() => readAloud.set(!aloud)}
          aria-pressed={aloud}
          aria-label="Read typed replies aloud"
          title={aloud ? 'Reading replies aloud' : 'Typed replies are silent'}
          className={`grid size-11 shrink-0 place-items-center rounded-full focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-arc ${aloud ? 'text-glint' : 'text-muted hover:text-text'}`}
        >
          <Icon name={aloud ? 'sound' : 'silent'} className="size-5" />
        </button>
      </div>
      {working ? (
        <button
          type="button"
          onClick={() => void conversation.stopTurn()}
          aria-label="Stop"
          className={`${ROUND} border border-alert/60 text-alert hover:bg-alert/10`}
        >
          <Icon name="stop" fill="currentColor" className="size-5" />
        </button>
      ) : (
        <button
          type="submit"
          aria-label="Send"
          disabled={!draft.trim()}
          className={`${ROUND} bg-arc text-ink hover:bg-glint`}
        >
          <Icon name="send" />
        </button>
      )}
    </form>
  )
}

function MicButton({ talk, disabled }: { talk: Conversation; disabled: boolean }) {
  const free = talk.mode === 'free'
  const live = talk.mode !== 'off'
  const { lit, label } = micButton(talk)

  function press() {
    if (free) conversation.endVoice()
    else void conversation.holdStart()
  }
  const release = () => void conversation.holdEnd()
  const isKey = (e: React.KeyboardEvent) => e.key === ' ' || e.key === 'Enter'

  return (
    <button
      type="button"
      disabled={
        disabled || (talk.busy && !live && talk.orb !== 'speaking' && talk.approvals.length === 0)
      }
      aria-pressed={lit}
      aria-label={label}
      title={label}
      onPointerDown={(e) => {
        if (e.button !== 0) return
        // Keeps the hold alive when a thumb slides off, which phones otherwise report as letting go.
        e.currentTarget.setPointerCapture(e.pointerId)
        press()
      }}
      onPointerUp={release}
      onPointerCancel={release}
      onContextMenu={(e) => e.preventDefault()} // a long press is talking, not asking for a menu
      onKeyDown={(e) => {
        if (!isKey(e)) return
        e.preventDefault()
        if (!e.repeat) press()
      }}
      onKeyUp={(e) => isKey(e) && release()}
      onBlur={release}
      className={`${ROUND} touch-none select-none [-webkit-touch-callout:none] ${
        lit
          ? 'bg-glint text-ink shadow-[0_0_28px_var(--color-arc)]'
          : 'border border-arc/50 text-glint hover:bg-arc/15'
      }`}
    >
      <Icon name={free ? 'stop' : 'mic'} fill={free ? 'currentColor' : 'none'} />
    </button>
  )
}
