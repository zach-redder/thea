'use client'

import { useRef, useState } from 'react'

import { Icon } from '@/components/icons'
import type { Mode } from '@/lib/api-client'
import { type HerState, MODES } from '@/lib/her-state'
import { play } from '@/lib/sound'
import { useEyes } from '@/lib/use-eyes'
import { errorText } from '@/lib/use-loaded'

const LIGHT: Record<HerState['state'], string> = {
  active: 'bg-glint shadow-[0_0_12px_var(--color-arc)]',
  private: 'border-2 border-glint shadow-[0_0_10px_var(--color-arc)]',
  asleep: 'bg-arc/45 animate-[breathe_5s_ease-in-out_infinite]',
  off: 'border-2 border-muted',
  crashed: 'bg-alert shadow-[0_0_14px_var(--color-alert)]',
}

export function Light({ state }: { state: HerState['state'] }) {
  return (
    <span
      aria-hidden
      className={`block size-2.5 shrink-0 rounded-full transition-all duration-500 ${LIGHT[state]}`}
    />
  )
}

/** How she is, always in view; opens the mode switcher. */
export function StatusButton({
  her,
  onOpen,
  className = '',
}: {
  her: HerState
  onOpen: () => void
  className?: string
}) {
  const { watching } = useEyes()
  return (
    <button
      type="button"
      aria-haspopup="dialog"
      aria-label={`THEA: ${her.label}${her.recording ? ', writing a transcript' : ''}${watching ? ', camera on' : ''}. Change mode`}
      onClick={onOpen}
      className={`flex min-h-11 items-center justify-center gap-2 rounded-full px-3 text-xs font-medium text-muted transition-colors hover:text-text focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-arc ${className}`}
    >
      <Light state={her.state} />
      <span className={her.state === 'crashed' ? 'text-alert' : her.recording ? 'text-glint' : ''}>
        {her.label}
      </span>
      {watching && <Icon name="eye" className="size-4 text-glint" />}
    </button>
  )
}

/** Awake, private, asleep or off. `ref` is the dialog, so the light can open it. */
export function ModeSwitcher({
  ref,
  her,
  mode,
  switchTo,
}: {
  ref: React.RefObject<HTMLDialogElement | null>
  her: HerState
  mode: Mode | null
  switchTo: (mode: Mode) => Promise<void>
}) {
  const [busy, setBusy] = useState<Mode | null>(null)
  const [failed, setFailed] = useState('')
  const pressedOutside = useRef(false)

  async function choose(next: Mode) {
    if (busy) return
    setBusy(next)
    setFailed('')
    try {
      await switchTo(next)
      play(next === 'active' ? 'listen' : next === 'private' ? 'confirm' : 'dismiss')
    } catch (err) {
      setFailed(errorText(err))
    } finally {
      setBusy(null)
    }
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby="mode-title"
      onPointerDown={(e) => (pressedOutside.current = e.target === e.currentTarget)}
      onClick={(e) => {
        if (pressedOutside.current && e.target === e.currentTarget) e.currentTarget.close()
      }}
      className="m-auto w-[min(26rem,calc(100vw-2rem))] rounded-card border border-arc/40 bg-panel p-0 text-text shadow-[0_0_60px_color-mix(in_oklab,var(--color-arc)_22%,transparent)] backdrop:bg-ink/75 backdrop:backdrop-blur-sm"
    >
      <div className="flex flex-col gap-4 p-5">
        <div className="flex items-center gap-4">
          <div className="flex-1">
            <h2 id="mode-title" className="flex items-center gap-2.5 text-lg font-semibold">
              <Light state={her.state} />
              {her.label}
            </h2>
            <p
              role="status"
              className={`text-sm ${her.state === 'crashed' ? 'text-alert' : 'text-muted'}`}
            >
              {/* The chosen mode explains itself below. */}
              {(her.state === 'crashed' || her.recording) && her.detail}
            </p>
          </div>
          <button
            type="button"
            onClick={() => ref.current?.close()}
            className="min-h-11 rounded-full px-3 text-sm font-semibold text-arc hover:underline focus-visible:outline-2 focus-visible:outline-arc"
          >
            Close
          </button>
        </div>
        <div role="group" aria-label="Mode" className="flex flex-col gap-2">
          {MODES.map((m) => (
            <button
              key={m.value}
              type="button"
              aria-pressed={mode === m.value}
              disabled={mode === null || busy !== null}
              onClick={() => void choose(m.value)}
              className={`flex items-center gap-4 rounded-xl border px-4 py-3 text-left transition-colors duration-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:cursor-default ${
                mode === m.value ? 'border-arc bg-arc/15' : 'border-line hover:border-arc/60'
              } ${mode === null ? 'opacity-50' : ''}`}
            >
              <Light state={m.value} />
              <span className="min-w-0">
                <span className="block font-semibold">{m.label}</span>
                <span className="block text-sm text-muted">{m.detail}</span>
              </span>
            </button>
          ))}
        </div>
        {failed && (
          <p role="alert" className="text-sm text-alert">
            {failed}
          </p>
        )}
      </div>
    </dialog>
  )
}
