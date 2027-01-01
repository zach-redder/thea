'use client'

import { type FormEvent, useState } from 'react'

import { LoadGate } from '@/components/load-gate'
import { type Phrase, theaApi } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { errorText, useLoaded } from '@/lib/use-loaded'

const FIELD =
  'w-full rounded-xl border border-line bg-ink/60 px-4 py-2.5 text-[15px] placeholder:text-muted/80 focus:border-arc focus:shadow-[0_0_0_4px_color-mix(in_oklab,var(--color-arc)_15%,transparent)] focus:outline-none'

/** Words of Zach's own that stand for a whole request, and which one the phone's Action button does. */
export function PhraseList() {
  const { data, state, error, reload } = useLoaded(theaApi.phrases)
  const [phrase, setPhrase] = useState('')
  const [request, setRequest] = useState('')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const items = data?.items ?? []

  async function change(work: () => Promise<unknown>, cue: 'confirm' | 'remove'): Promise<boolean> {
    setBusy(true)
    setFailed('')
    try {
      await work()
      play(cue)
      reload()
      return true
    } catch (err) {
      setFailed(errorText(err))
      return false
    } finally {
      setBusy(false)
    }
  }

  async function add(e: FormEvent) {
    e.preventDefault()
    if (await change(() => theaApi.addPhrase({ phrase, request, onButton: false }), 'confirm')) {
      setPhrase('')
      setRequest('')
    }
  }

  const putOnButton = ({ phrase, request, onButton }: Phrase) =>
    change(() => theaApi.addPhrase({ phrase, request, onButton: !onButton }), 'confirm')

  if (state === 'unpaired') return null
  return (
    <section aria-labelledby="phrases" className="flex flex-col gap-4 frame p-6">
      <div className="flex flex-col gap-1">
        <h2 id="phrases" className="text-lg font-semibold">
          Phrases
        </h2>
        <p className="text-sm text-muted">
          A few words that stand for a whole request. They count only when they&rsquo;re all you
          say.
        </p>
      </div>
      {state !== 'ready' && <LoadGate state={state} error={error} onRetry={reload} rows={1} />}
      {items.length > 0 && (
        <ul className="flex flex-col divide-y divide-line">
          {items.map((p) => (
            <li key={p.id} className="flex flex-col gap-1 py-3">
              <p className="font-medium break-words">“{p.phrase}”</p>
              <p className="text-sm break-words text-muted">{p.request}</p>
              <div className="flex flex-wrap items-center gap-x-4 text-sm font-semibold">
                <button
                  type="button"
                  aria-pressed={p.onButton}
                  disabled={busy}
                  onClick={() => void putOnButton(p)}
                  className={`min-h-11 hover:underline focus-visible:outline-2 focus-visible:outline-arc disabled:opacity-40 ${p.onButton ? 'text-glint' : 'text-arc'}`}
                >
                  {p.onButton ? 'On the Action button' : 'Put on the Action button'}
                </button>
                <button
                  type="button"
                  aria-label={`Delete “${p.phrase}”`}
                  disabled={busy}
                  onClick={() => void change(() => theaApi.deletePhrase(p.id), 'remove')}
                  className="min-h-11 text-muted hover:text-alert focus-visible:outline-2 focus-visible:outline-arc disabled:opacity-40"
                >
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={(e) => void add(e)} className="flex flex-col gap-3">
        <label className="flex flex-col gap-1 text-sm text-muted">
          When I say
          <input
            value={phrase}
            onChange={(e) => setPhrase(e.target.value)}
            placeholder="Movie time"
            maxLength={80}
            required
            className={`${FIELD} text-text`}
          />
        </label>
        <label className="flex flex-col gap-1 text-sm text-muted">
          Do this
          <textarea
            value={request}
            onChange={(e) => setRequest(e.target.value)}
            placeholder="Dim the living room to 20% and play my film playlist"
            maxLength={1000}
            rows={2}
            required
            className={`${FIELD} resize-y text-text`}
          />
        </label>
        <button
          type="submit"
          disabled={busy || !phrase.trim() || !request.trim()}
          className="self-start min-h-11 rounded-full border border-arc bg-arc/20 px-5 text-sm font-semibold text-glint transition-colors hover:bg-arc/30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40"
        >
          Add phrase
        </button>
      </form>
      {failed && (
        <p role="alert" className="text-sm text-alert">
          {failed}
        </p>
      )}
    </section>
  )
}
