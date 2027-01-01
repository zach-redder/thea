'use client'

import { Check } from '@/components/check'
import { Segments } from '@/components/segments'
import { LENGTHS } from '@/lib/tasks'

const LONG: { value: number | null; label: string }[] = [
  { value: null, label: 'Until done' },
  ...LENGTHS.map((m) => ({ value: m, label: `${m} min` })),
]

export type How = { minutes: number | null; hardcore: boolean }

/** How the next focus session goes: how long, and whether he can leave it. */
export function FocusHow({ how, onChange }: { how: How; onChange: (how: How) => void }) {
  return (
    <div className="flex flex-col gap-2">
      <Segments
        label="How long"
        value={how.minutes}
        options={LONG}
        onChange={(minutes) => onChange({ ...how, minutes })}
      />
      <Check on={how.hardcore} onChange={(hardcore) => onChange({ ...how, hardcore })}>
        Hardcore
      </Check>
      {how.hardcore && (
        <p className="text-sm text-muted">
          You can’t end it. It’s over when the time is up, or when THEA agrees that the task is
          done. Without a length it takes the task’s own guess, or 50 minutes.
        </p>
      )}
    </div>
  )
}
