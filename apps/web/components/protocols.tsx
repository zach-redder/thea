'use client'

import { useEffect, useState } from 'react'

import { LoadGate } from '@/components/load-gate'
import { theaApi } from '@/lib/api-client'
import { conversation } from '@/lib/conversation'
import { capital } from '@/lib/learned'
import { play } from '@/lib/sound'
import { errorText, useLoaded } from '@/lib/use-loaded'

/** Starts and ends them. In Settings also what each does, and away with it. */
export function Protocols({ brief = false }: { brief?: boolean }) {
  const { data, setData, state, error, reload } = useLoaded(theaApi.protocols)
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState('')
  const [failed, setFailed] = useState(false)

  // Started or ended by voice, or on another screen.
  useEffect(() => conversation.overhear((event) => event.type === 'protocol' && reload()), [reload])

  async function change(work: () => Promise<string>) {
    setBusy(true)
    setSaid('')
    setFailed(false)
    try {
      setSaid(await work())
    } catch (err) {
      setFailed(true)
      setSaid(errorText(err))
    } finally {
      setBusy(false)
      reload()
    }
  }

  const run = (name: string | null) => {
    if (data) setData({ ...data, active: name })
    play(name ? 'open' : 'close')
    return change(async () => (await theaApi.runProtocol(name)).said)
  }
  const remove = (name: string) =>
    change(async () => {
      await theaApi.deleteProtocol(name)
      play('remove')
      return ''
    })

  if (state !== 'ready' && !data)
    return <LoadGate state={state} error={error} onRetry={reload} rows={2} />
  return (
    <>
      <ul className="flex flex-col gap-2">
        {data?.items.map((p) => {
          const on = data.active === p.name
          return (
            <li key={p.name} className="flex flex-col gap-1">
              <button
                type="button"
                aria-pressed={on}
                disabled={busy}
                onClick={() => void run(on ? null : p.name)}
                className={`flex min-h-12 items-center justify-between gap-4 rounded-2xl border px-4 py-2 text-left transition-[background-color,border-color,box-shadow] duration-300 focus-visible:outline-2 focus-visible:outline-arc disabled:cursor-progress ${
                  on
                    ? 'border-glint bg-arc/25 shadow-[0_0_24px_-6px_var(--color-arc)]'
                    : 'border-line hover:border-arc hover:bg-arc/10'
                }`}
              >
                <span className={`font-medium ${on ? 'glow text-glint' : ''}`}>
                  {capital(p.name)}
                </span>
                <span className="text-sm text-muted">{on ? 'On. Tap to end' : 'Start'}</span>
              </button>
              {!brief && (
                <div className="flex items-start justify-between gap-4 px-4 text-sm text-muted">
                  <p className="min-w-0 break-words">
                    {[...p.steps, ...(p.quiet ? ['No remarks'] : [])].join(', ')}
                  </p>
                  <button
                    type="button"
                    aria-label={`Remove ${p.name}`}
                    disabled={busy}
                    onClick={() => void remove(p.name)}
                    className="-my-3 min-h-11 shrink-0 font-semibold hover:text-alert focus-visible:outline-2 focus-visible:outline-arc disabled:opacity-40"
                  >
                    Remove
                  </button>
                </div>
              )}
            </li>
          )
        })}
      </ul>
      {data?.items.length === 0 && (
        <p className="text-sm text-muted">None yet. Describe one to her and she keeps it.</p>
      )}
      {said && (
        <p
          role={failed ? 'alert' : 'status'}
          className={`text-sm ${failed ? 'text-alert' : 'text-glint'}`}
        >
          {said}
        </p>
      )}
    </>
  )
}

export function ProtocolsCard() {
  return (
    <section aria-labelledby="protocols" className="flex flex-col gap-4 frame p-6">
      <div className="flex flex-col gap-1">
        <h2 id="protocols" className="text-lg font-semibold">
          Protocols
        </h2>
        <p className="text-sm text-muted">
          Say the name and the lights, music, windows and her manner change together. “Back to
          normal” undoes it. To make one, tell her what should happen: “When I say game time, dim
          the lights and open Steam.”
        </p>
      </div>
      <Protocols />
    </section>
  )
}
