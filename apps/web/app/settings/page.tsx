import { PairingCard } from '@/components/pairing-card'
import { SoundToggle } from '@/components/sound-toggle'

export default function SettingsPage() {
  return (
    <section className="flex flex-col gap-6 pt-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">Settings</h1>
        <p className="max-w-prose text-muted">
          Pair this device first. Connected accounts, how much THEA can do on her own, and privacy
          switches come later.
        </p>
      </div>
      <PairingCard />
      <SoundToggle />
    </section>
  )
}
