import { ActionButtonCard } from '@/components/action-button-card'
import { AttentionCard, LearnedCard } from '@/components/attention-card'
import { BriefCard } from '@/components/brief-card'
import { ConnectedAccounts } from '@/components/connected-accounts'
import { EyesCard } from '@/components/eyes-card'
import { ListeningToggle } from '@/components/listening-toggle'
import { PairingCard } from '@/components/pairing-card'
import { PermissionToggle } from '@/components/permission-toggle'
import { PhraseList } from '@/components/phrase-list'
import { PreferenceList } from '@/components/preference-list'
import { ProtocolsCard } from '@/components/protocols'
import { PushToggle } from '@/components/push-toggle'
import { RemarksToggle } from '@/components/remarks-toggle'
import { SoundToggle } from '@/components/sound-toggle'
import { VersionLine } from '@/components/version-line'
import { VoiceCard } from '@/components/voice-card'

export default function SettingsPage() {
  return (
    <section className="flex flex-col gap-6 pt-6">
      <div className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold tracking-tight">Settings</h1>
        <p className="max-w-prose text-muted">
          Pair this device, connect the accounts THEA should know about, and give her your own
          phrases.
        </p>
      </div>
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <ConnectedAccounts />
        <div className="flex flex-col gap-5 max-xl:-order-1">
          <PairingCard />
          <ListeningToggle />
          <VoiceCard />
          <EyesCard />
          <PermissionToggle />
          <AttentionCard />
          <RemarksToggle />
          <LearnedCard />
          <ProtocolsCard />
          <PreferenceList />
          <PushToggle />
          <ActionButtonCard />
          <BriefCard />
          <SoundToggle />
          <PhraseList />
        </div>
      </div>
      <VersionLine />
    </section>
  )
}
