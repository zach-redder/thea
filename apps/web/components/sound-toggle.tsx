'use client'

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
      <button
        type="button"
        role="switch"
        aria-checked={on}
        aria-labelledby="sound-label"
        disabled={muted === undefined}
        onClick={() => {
          soundPrefs.setMuted(on)
          if (!on) play('confirm')
        }}
        className={`relative h-7 w-12 shrink-0 rounded-full border transition-colors duration-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc ${
          on ? 'border-arc bg-arc/30' : 'border-line bg-ink'
        }`}
      >
        <span
          className={`absolute top-1/2 size-5 -translate-y-1/2 rounded-full transition-all duration-300 ${
            on ? 'left-6 bg-glint shadow-[0_0_12px_var(--color-arc)]' : 'left-1 bg-muted'
          }`}
        />
      </button>
    </div>
  )
}
