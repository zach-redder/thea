'use client'

import { useEffect, useState } from 'react'

import { LoadGate } from '@/components/load-gate'
import { theaApi } from '@/lib/api-client'
import { formatTime } from '@/lib/dates'
import { play } from '@/lib/sound'
import { lookAgain } from '@/lib/use-her-state'
import { errorText, useLoaded } from '@/lib/use-loaded'

const REFRESH_MS = 5000

const savedOn = (iso: string) =>
  new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(iso),
  )

/** Start and stop a transcript, and read the saved ones. */
export function TranscriptBook() {
  const { data, setData, state, error, reload } = useLoaded(theaApi.transcripts)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<{ text: string; bad: boolean } | null>(null)
  const [open, setOpen] = useState<{ name: string; text: string } | null>(null)

  // It can also be started or stopped by voice.
  useEffect(() => {
    if (busy) return
    const timer = setInterval(() => document.visibilityState === 'visible' && reload(), REFRESH_MS)
    return () => clearInterval(timer)
  }, [busy, reload])

  async function toggle() {
    if (!data) return
    setBusy(true)
    setNotice(null)
    try {
      if (data.running) {
        const saved = await theaApi.stopTranscript()
        setNotice({
          text: saved.name
            ? `Saved as ${saved.name}`
            : 'Nobody said anything, so nothing was saved.',
          bad: false,
        })
        play('confirm')
        reload()
      } else {
        setData(await theaApi.startTranscript())
        play('listen')
      }
      lookAgain()
    } catch (err) {
      setNotice({ text: errorText(err), bad: true })
    } finally {
      setBusy(false)
    }
  }

  async function read(name: string) {
    if (open?.name === name) return setOpen(null)
    setNotice(null)
    try {
      setOpen(await theaApi.transcript(name))
    } catch (err) {
      setNotice({ text: errorText(err), bad: true })
    }
  }

  if (!data || state === 'unpaired')
    return <LoadGate state={state} error={error} onRetry={reload} />
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4 frame px-5 py-4">
        <p className="flex items-center gap-3" role="status">
          <span
            aria-hidden
            className={`size-3 rounded-full ${data.running ? 'animate-[breathe_1.6s_ease-in-out_infinite] bg-glint shadow-[0_0_16px_var(--color-arc)]' : 'border-2 border-muted'}`}
          />
          {busy && data.running
            ? 'Writing the summary'
            : data.running && data.startedAt
              ? `Writing since ${formatTime(data.startedAt)}`
              : 'Not writing'}
        </p>
        <button
          type="button"
          disabled={busy}
          onClick={() => void toggle()}
          className="min-h-11 rounded-full border border-arc bg-arc/20 px-5 text-sm font-semibold text-glint transition-colors hover:bg-arc/30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40"
        >
          {data.running ? 'Stop and save' : 'Start a transcript'}
        </button>
      </div>
      {notice && (
        <p
          role={notice.bad ? 'alert' : 'status'}
          className={`text-sm ${notice.bad ? 'text-alert' : 'text-glint'}`}
        >
          {notice.text}
        </p>
      )}
      {data.items.length === 0 ? (
        <p className="text-muted">
          Nothing saved yet. Start one here, or say &ldquo;Hey THEA, take a transcript&rdquo;.
        </p>
      ) : (
        <ul className="flex flex-col gap-3">
          {data.items.map((t) => (
            <li key={t.name} className="rounded-xl border border-line bg-panel/60">
              <button
                type="button"
                aria-expanded={open?.name === t.name}
                onClick={() => void read(t.name)}
                className="flex w-full flex-col gap-0.5 rounded-xl px-5 py-3 text-left transition-colors hover:bg-panel focus-visible:outline-2 focus-visible:outline-arc"
              >
                <span className="font-medium break-words">{t.name.replace(/\.md$/, '')}</span>
                <time dateTime={t.savedAt} className="text-xs text-muted">
                  Saved {savedOn(t.savedAt)}
                </time>
              </button>
              {open?.name === t.name && (
                <p className="max-w-[72ch] border-t border-line px-5 py-4 text-[15px] leading-relaxed break-words whitespace-pre-wrap">
                  {open.text}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
