'use client'

import { Switch } from '@/components/switch'
import { play, soundPrefs } from '@/lib/sound'
import { useSoundMuted } from '@/lib/use-sound-muted'

export function SoundToggle() {
  const muted = useSoundMuted()
  const on = muted === false

  return (
    <div className="flex items-center justify-between gap-6 rounded-[var(--radius-card)] border border-line bg-panel px-5 py-4">
      <div className="flex flex-col gap-1">
        <span id="sound-label" className="font-semibold">
          Interface sounds
        </span>
        <span className="text-sm text-muted">Soft tones when something you did takes effect.</span>
      </div>
      <Switch
        on={on}
        labelledBy="sound-label"
        disabled={muted === undefined}
        onToggle={() => {
          soundPrefs.setMuted(on)
          if (!on) play('confirm')
        }}
      />
    </div>
  )
}
