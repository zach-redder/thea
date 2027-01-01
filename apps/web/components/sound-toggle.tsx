'use client'

import { SettingRow } from '@/components/setting'
import { Switch } from '@/components/switch'
import { play, soundPrefs } from '@/lib/sound'
import { useSoundMuted } from '@/lib/use-sound-muted'

export function SoundToggle() {
  const muted = useSoundMuted()
  const on = muted === false

  return (
    <SettingRow
      id="sound-label"
      title="Interface sounds"
      hint="Soft tones when something you did takes effect."
      control={
        <Switch
          on={on}
          labelledBy="sound-label"
          disabled={muted === undefined}
          onToggle={() => {
            soundPrefs.setMuted(on)
            if (!on) play('confirm')
          }}
        />
      }
    />
  )
}
