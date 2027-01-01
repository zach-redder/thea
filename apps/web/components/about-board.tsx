'use client'

import { type FormEvent, useState } from 'react'

import { Columns } from '@/components/columns'
import { DateField } from '@/components/date-field'
import { LoadGate } from '@/components/load-gate'
import { Select } from '@/components/select'
import { ABOUT, changes, label, shown, summary, type Draft } from '@/lib/about'
import { type RecordGroup, type RecordItem, theaApi } from '@/lib/api-client'
import { plainDay } from '@/lib/calendar'
import { play } from '@/lib/sound'
import { errorText, useLoaded } from '@/lib/use-loaded'

const FIELD =
  'w-full min-h-11 rounded-xl border border-line bg-ink/60 px-4 py-2.5 text-[15px] text-text focus:border-arc focus:shadow-[0_0_0_4px_color-mix(in_oklab,var(--color-arc)_15%,transparent)] focus:outline-none'
const LINK =
  'min-h-11 text-sm font-semibold hover:underline focus-visible:outline-2 focus-visible:outline-arc disabled:opacity-40'
const LINE = 70 // letters
const LONG = ['notes', 'description', 'progress_notes']

const YES_NO = [
  { value: '', label: 'Not set' },
  { value: 'yes', label: 'Yes' },
  { value: 'no', label: 'No' },
]

/** Roughly, in lines: the heading, then each item with what's known about it. */
function height({ single, fields, items }: RecordGroup): number {
  const name = single ? '' : fields[0].name
  const lines = items.map((i) => 1.5 + summary(i.values, name).length / LINE)
  return lines.reduce((sum, n) => sum + n, 4)
}

/** Everything she has on record about Zach, to fill in and correct. */
export function AboutBoard() {
  const { data, state, error, reload } = useLoaded(theaApi.records)
  if (!data) return <LoadGate state={state} error={error} onRetry={reload} rows={5} />
  return (
    <Columns
      width={480}
      items={ABOUT.flatMap((about) => {
        const group = data.groups.find((g) => g.kind === about.kind)
        if (!group) return []
        return [
          {
            key: about.kind,
            tall: height(group),
            card: <Section {...about} group={group} onChange={reload} />,
          },
        ]
      })}
    />
  )
}

function Section({
  title,
  blurb,
  add,
  group,
  onChange,
}: {
  title: string
  blurb: string
  add: string
  group: RecordGroup
  onChange: () => void
}) {
  const [editing, setEditing] = useState<number | 'new' | null>(null)
  const name = group.single ? '' : group.fields[0].name
  const only = group.single ? group.items[0] : undefined
  const close = () => setEditing(null)

  async function save(id: number | undefined, fields: Record<string, unknown>) {
    if (Object.keys(fields).length > 0) await theaApi.saveRecord({ kind: group.kind, id, fields })
    play('confirm')
    close()
    onChange()
  }

  return (
    <section aria-labelledby={`about-${group.kind}`} className="flex flex-col gap-3 frame p-5">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 id={`about-${group.kind}`} className="font-semibold">
            {title}
          </h2>
          <p className="text-sm text-muted">{blurb}</p>
        </div>
        {editing === null && (
          <button
            type="button"
            onClick={() => setEditing(only?.id ?? 'new')}
            className={`${LINK} shrink-0 text-arc`}
          >
            {group.single ? (only ? 'Edit' : 'Fill in') : `Add ${add}`}
          </button>
        )}
      </div>
      {editing === 'new' && (
        <RecordForm group={group} onSave={(fields) => save(undefined, fields)} onCancel={close} />
      )}
      {group.items.length > 0 && (
        <ul className="flex flex-col divide-y divide-line">
          {group.items.map((item) =>
            editing === item.id ? (
              <li key={item.id} className="py-3">
                <RecordForm
                  group={group}
                  item={item}
                  onSave={(fields) => save(item.id, fields)}
                  onCancel={close}
                  onDelete={
                    group.single
                      ? undefined
                      : async () => {
                          await theaApi.deleteRecord({ kind: group.kind, id: item.id })
                          play('remove')
                          close()
                          onChange()
                        }
                  }
                />
              </li>
            ) : (
              <li key={item.id} className="flex items-center gap-4 py-2">
                <div className="min-w-0 flex-1">
                  {name && (
                    <p className="font-medium break-words">
                      {shown(item.values.find((v) => v.name === name)?.value)}
                    </p>
                  )}
                  <p className="text-sm break-words text-muted">{summary(item.values, name)}</p>
                </div>
                {!group.single && (
                  <button
                    type="button"
                    aria-label={`Edit ${shown(item.values.find((v) => v.name === name)?.value)}`}
                    onClick={() => setEditing(item.id)}
                    className={`${LINK} text-muted`}
                  >
                    Edit
                  </button>
                )}
              </li>
            ),
          )}
        </ul>
      )}
    </section>
  )
}

function RecordForm({
  group,
  item,
  onSave,
  onCancel,
  onDelete,
}: {
  group: RecordGroup
  item?: RecordItem
  onSave: (fields: Record<string, unknown>) => Promise<void>
  onCancel: () => void
  onDelete?: () => Promise<void>
}) {
  const fields = group.fields.filter((f) => f.type !== 'other')
  const [before] = useState<Draft>(() =>
    Object.fromEntries(
      fields.map((f) => [f.name, shown(item?.values.find((v) => v.name === f.name)?.value)]),
    ),
  )
  const [now, setNow] = useState(before)
  const [today] = useState(() => plainDay(new Date()))
  const [busy, setBusy] = useState(false)
  const [sure, setSure] = useState(false)
  const [failed, setFailed] = useState('')

  async function run(work: () => Promise<void>) {
    setBusy(true)
    setFailed('')
    try {
      await work()
    } catch (err) {
      setFailed(errorText(err))
      setBusy(false)
    }
  }

  return (
    <form
      onSubmit={(e: FormEvent) => {
        e.preventDefault()
        void run(() => onSave(changes(fields, before, now)))
      }}
      onKeyDown={(e) => e.key === 'Escape' && onCancel()}
      className="grid gap-3 rounded-xl border border-arc/40 bg-panel/80 p-4 sm:grid-cols-2"
    >
      {fields.map(({ name, type }, i) => {
        const put = (value: string) => setNow((was) => ({ ...was, [name]: value }))
        const common = {
          value: now[name],
          autoFocus: i === 0,
          required: i === 0 && !group.single,
          className: FIELD,
          onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
            put(e.target.value),
        }
        const long = LONG.includes(name)
        return (
          <label
            key={name}
            className={`flex flex-col gap-1 text-sm text-muted ${long || i === 0 ? 'sm:col-span-2' : ''}`}
          >
            {label(name)}
            {type === 'words' && ' (separate with commas)'}
            {name === 'closeness' && ' (1 to 5)'}
            {type === 'yes_no' ? (
              <Select label={label(name)} value={now[name]} options={YES_NO} onChange={put} />
            ) : type === 'date' ? (
              <DateField
                label={label(name)}
                value={now[name]}
                today={today}
                onChange={put}
                clearable
              />
            ) : long ? (
              <textarea {...common} rows={2} maxLength={2000} />
            ) : (
              <input {...common} type={type === 'number' ? 'number' : 'text'} maxLength={2000} />
            )}
          </label>
        )
      })}
      <div className="flex flex-wrap items-center gap-4 sm:col-span-2">
        <button
          type="submit"
          disabled={busy}
          className="min-h-11 rounded-full border border-arc bg-arc/20 px-5 text-sm font-semibold text-glint transition-colors hover:bg-arc/30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40"
        >
          Save
        </button>
        <button type="button" onClick={onCancel} className={`${LINK} text-muted`}>
          Cancel
        </button>
        {onDelete && (
          <button
            type="button"
            disabled={busy}
            onClick={() => (sure ? void run(onDelete) : setSure(true))}
            className={`${LINK} ml-auto text-alert`}
          >
            {sure ? 'Delete for good?' : 'Delete'}
          </button>
        )}
      </div>
      {failed && (
        <p role="alert" className="text-sm text-alert sm:col-span-2">
          {failed}
        </p>
      )}
    </form>
  )
}
