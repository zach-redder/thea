'use client'

import { useState } from 'react'

import { LoadGate } from '@/components/load-gate'
import { SettingRow } from '@/components/setting'
import { Switch } from '@/components/switch'
import { type Attention, theaApi } from '@/lib/api-client'
import { kindName, often } from '@/lib/learned'
import { play } from '@/lib/sound'
import { errorText, useLoaded } from '@/lib/use-loaded'

const SWITCHES: Record<keyof Attention, { label: string; on: string; off: string }> = {
  nameOnly: {
    label: 'Only when I say her name',
    on: 'In a room she waits for “THEA” every time.',
    off: 'She works out whether you mean her. When it’s unclear, that one sentence goes to Claude.',
  },
  looks: {
    label: 'Sees what I’m doing',
    on: 'Looks at the window you’re in now and then. Each look goes to Claude as a picture and isn’t kept. Banking, sign-in, private and game windows are left out.',
    off: 'She only knows what your windows are called.',
  },
  finds: {
    label: 'Finds my tasks',
    on: 'From Notion, GitHub, Gmail, Obsidian, and pages like your assignments. New mail and such pages go to Claude to be read.',
    off: 'Only what you add, or ask her to add, is on the list.',
  },
  catchUp: {
    label: 'Catches me up',
    on: 'Back after an hour or more, the lights come up and she tells you what you missed.',
    off: 'She waits until you ask.',
  },
  routines: {
    label: 'Learns my routines',
    on: 'Asks for what you usually do about now. Never without a yes.',
    off: 'She doesn’t bring up what you usually do.',
  },
  bookends: {
    label: 'Starts and ends the day',
    on: 'A word about the day in the morning, a short wrap-up in the evening.',
    off: 'She lets the day begin and end by itself.',
  },
  offers: {
    label: 'Offers a protocol',
    on: 'When one goes with what you’re doing. Once a day each, and she stops after three you didn’t take.',
    off: 'Protocols only start when you ask.',
  },
  prepares: {
    label: 'Gets things ready',
    on: 'Opens files before something on your calendar or a focus session, and leaves replies in your Gmail drafts. She never sends one.',
    off: 'She waits until you ask.',
  },
}

/** One way she may act without being asked. */
export function AttentionRow({ what }: { what: keyof Attention }) {
  const { data, setData, state, error } = useLoaded(theaApi.attention)
  const [failed, setFailed] = useState('')
  const { label, on, off } = SWITCHES[what]

  async function flip() {
    if (!data) return
    const to = !data[what]
    setFailed('')
    setData({ ...data, [what]: to })
    try {
      // They're saved together, and another row may have been switched since this one looked.
      await theaApi.setAttention({ ...(await theaApi.attention()), [what]: to })
      play(to ? 'confirm' : 'dismiss')
    } catch (err) {
      setData(data)
      setFailed(errorText(err))
    }
  }

  if (state === 'unpaired') return null
  const problem = failed || (state === 'error' && error)
  return (
    <SettingRow
      id={`${what}-label`}
      title={label}
      hint={problem || (data?.[what] ? on : off)}
      bad={Boolean(problem)}
      control={
        <Switch
          on={data?.[what] ?? false}
          labelledBy={`${what}-label`}
          disabled={!data}
          onToggle={() => void flip()}
        />
      }
    />
  )
}

/** What she makes of which remarks get an answer. */
export function LearnedCard() {
  const { data, state, error, reload } = useLoaded(theaApi.learned)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')

  async function forget() {
    setBusy(true)
    setFailed('')
    try {
      await theaApi.forgetLearned()
      play('remove')
      reload()
    } catch (err) {
      setFailed(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  if (state === 'unpaired') return null
  const nothing = data && !data.remarks.length && !data.wrong && !data.missed && !data.jokes.length
  return (
    <section aria-labelledby="learned" className="flex flex-col gap-4 frame p-6">
      <div className="flex flex-col gap-1">
        <h2 id="learned" className="text-lg font-semibold">
          What she has learned
        </h2>
        <p className="text-sm text-muted">
          Remarks you answer come more often, ones you ignore less. “Not now” buys you an hour of
          quiet.
        </p>
      </div>
      {state !== 'ready' && <LoadGate state={state} error={error} onRetry={reload} rows={1} />}
      {nothing && <p className="text-sm text-muted">Nothing yet. She needs a few days with you.</p>}
      {data && data.remarks.length > 0 && (
        <table className="w-full text-sm">
          <thead className="text-left text-muted">
            <tr>
              <th className="pb-2 font-normal">Remark</th>
              <th className="pb-2 font-normal">Answered</th>
              <th className="pb-2 font-normal">Now</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {data.remarks.map((r) => (
              <tr key={r.kind}>
                <td className="py-2 pr-3">{kindName(r.kind)}</td>
                <td className="py-2 pr-3 whitespace-nowrap tabular-nums">
                  {r.answered} of {r.answered + r.ignored}
                </td>
                <td className="py-2 text-glint">{often(r.willing)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {data && (data.wrong > 0 || data.missed > 0) && (
        <p className="text-sm text-muted">
          Answered when you didn’t mean her: {data.wrong}. Missed when you did: {data.missed}.
        </p>
      )}
      {data && data.jokes.length > 0 && (
        <div className="flex flex-col gap-1 text-sm">
          <h3 className="text-muted">Running jokes</h3>
          <ul className="flex flex-col gap-1">
            {data.jokes.map((joke) => (
              <li key={joke}>{joke}</li>
            ))}
          </ul>
        </div>
      )}
      {data && !nothing && (
        <button
          type="button"
          disabled={busy}
          onClick={() => void forget()}
          className="min-h-11 self-start text-sm font-semibold text-muted hover:text-alert focus-visible:outline-2 focus-visible:outline-arc disabled:opacity-40"
        >
          Start over
        </button>
      )}
      {failed && (
        <p role="alert" className="text-sm text-alert">
          {failed}
        </p>
      )}
    </section>
  )
}
