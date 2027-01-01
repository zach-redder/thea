'use client'

import { type FormEvent, useState } from 'react'

import { LoadGate } from '@/components/load-gate'
import { theaApi } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { errorText, useLoaded } from '@/lib/use-loaded'

/** How Zach wants her to be. She adds to it herself when they correct her. */
export function PreferenceList() {
  const { data, state, error, reload } = useLoaded(theaApi.preferences)
  const [text, setText] = useState('')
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
    if (await change(() => theaApi.addPreference(text), 'confirm')) setText('')
  }

  if (state === 'unpaired') return null
  return (
    <section aria-labelledby="preferences" className="flex flex-col gap-4 frame p-6">
      <div className="flex flex-col gap-1">
        <h2 id="preferences" className="text-lg font-semibold">
          How she should be
        </h2>
        <p className="text-sm text-muted">
          Tell her “shorter answers” or “stop doing that” and it ends up here. She follows these
          every time.
        </p>
      </div>
      {state !== 'ready' && <LoadGate state={state} error={error} onRetry={reload} rows={1} />}
      {items.length > 0 && (
        <ul className="flex flex-col divide-y divide-line">
          {items.map((p) => (
            <li key={p.id} className="flex items-center justify-between gap-4 py-1">
              <p className="min-w-0 break-words">{p.text}</p>
              <button
                type="button"
                aria-label={`Drop “${p.text}”`}
                disabled={busy}
                onClick={() => void change(() => theaApi.deletePreference(p.id), 'remove')}
                className="min-h-11 shrink-0 text-sm font-semibold text-muted hover:text-alert focus-visible:outline-2 focus-visible:outline-arc disabled:opacity-40"
              >
                Drop
              </button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={(e) => void add(e)} className="flex flex-wrap items-end gap-3">
        <label className="flex min-w-48 flex-1 flex-col gap-1 text-sm text-muted">
          From now on
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Give me distances in miles"
            maxLength={200}
            required
            className="w-full rounded-xl border border-line bg-ink/60 px-4 py-2.5 text-[15px] text-text placeholder:text-muted/80 focus:border-arc focus:shadow-[0_0_0_4px_color-mix(in_oklab,var(--color-arc)_15%,transparent)] focus:outline-none"
          />
        </label>
        <button
          type="submit"
          disabled={busy || !text.trim()}
          className="min-h-11 rounded-full border border-arc bg-arc/20 px-5 text-sm font-semibold text-glint transition-colors hover:bg-arc/30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40"
        >
          Add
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
