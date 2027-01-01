'use client'

import { useSyncExternalStore, type ReactNode } from 'react'

import { ActionButtonCard } from '@/components/action-button-card'
import { AttentionRow, LearnedCard } from '@/components/attention-card'
import { BriefRow } from '@/components/brief-card'
import { Columns } from '@/components/columns'
import { ConnectedAccounts } from '@/components/connected-accounts'
import { EyesRow } from '@/components/eyes-card'
import { Icon, type IconName } from '@/components/icons'
import { ListeningToggle } from '@/components/listening-toggle'
import { PairingCard } from '@/components/pairing-card'
import { PermissionToggle } from '@/components/permission-toggle'
import { PhraseList } from '@/components/phrase-list'
import { PreferenceList } from '@/components/preference-list'
import { ProtocolsCard } from '@/components/protocols'
import { PushToggle } from '@/components/push-toggle'
import { RemarksToggle } from '@/components/remarks-toggle'
import { SettingPanel } from '@/components/setting'
import { SoundToggle } from '@/components/sound-toggle'
import { VersionLine } from '@/components/version-line'
import { VoiceRow } from '@/components/voice-card'
import { useApiToken } from '@/lib/use-api-token'

type Part = { id: string; icon: IconName; title: string; about: string; body: ReactNode }

const PARTS: Part[] = [
  {
    id: 'senses',
    icon: 'mic',
    title: 'Hearing and sight',
    about: 'What she hears and sees',
    body: (
      <Columns
        most={2}
        items={[
          {
            key: 'hearing',
            tall: 5,
            card: (
              <SettingPanel title="Hearing">
                <ListeningToggle />
                <AttentionRow what="nameOnly" />
                <VoiceRow />
              </SettingPanel>
            ),
          },
          {
            key: 'sight',
            tall: 4,
            card: (
              <SettingPanel title="Sight">
                <AttentionRow what="looks" />
                <EyesRow />
              </SettingPanel>
            ),
          },
        ]}
      />
    ),
  },
  {
    id: 'initiative',
    icon: 'bell',
    title: 'On her own',
    about: 'When she speaks up or acts',
    body: (
      <Columns
        items={[
          {
            key: 'speaking',
            tall: 6,
            card: (
              <SettingPanel title="Speaking up">
                <RemarksToggle />
                <AttentionRow what="bookends" />
                <AttentionRow what="catchUp" />
                <AttentionRow what="routines" />
                <AttentionRow what="offers" />
                <BriefRow />
              </SettingPanel>
            ),
          },
          {
            key: 'doing',
            tall: 3.5,
            card: (
              <SettingPanel title="Doing things">
                <PermissionToggle />
                <AttentionRow what="finds" />
                <AttentionRow what="prepares" />
              </SettingPanel>
            ),
          },
          { key: 'learned', tall: 3, card: <LearnedCard /> },
        ]}
      />
    ),
  },
  {
    id: 'yours',
    icon: 'protocol',
    title: 'Your way',
    about: 'Protocols, phrases and manner',
    body: (
      <Columns
        items={[
          { key: 'protocols', tall: 5, card: <ProtocolsCard /> },
          { key: 'phrases', tall: 5, card: <PhraseList /> },
          { key: 'manner', tall: 3, card: <PreferenceList /> },
        ]}
      />
    ),
  },
  {
    id: 'accounts',
    icon: 'account',
    title: 'Accounts',
    about: 'What she can reach',
    body: <ConnectedAccounts />,
  },
  {
    id: 'device',
    icon: 'device',
    title: 'This device',
    about: 'Pairing, alerts and sound',
    body: (
      <Columns
        most={2}
        items={[
          { key: 'pairing', tall: 3, card: <PairingCard /> },
          {
            key: 'device',
            tall: 3,
            card: (
              <SettingPanel title="Alerts and sound">
                <PushToggle />
                <SoundToggle />
              </SettingPanel>
            ),
          },
          { key: 'button', tall: 3, card: <ActionButtonCard /> },
        ]}
      />
    ),
  },
]

function onHash(changed: () => void) {
  window.addEventListener('hashchange', changed)
  return () => window.removeEventListener('hashchange', changed)
}

const inSight = (link: HTMLAnchorElement | null) =>
  link?.scrollIntoView({ block: 'nearest', inline: 'center' })

/** One part at a time; the address remembers which. */
export function SettingsBoard() {
  const token = useApiToken()
  const hash = useSyncExternalStore(
    onHash,
    () => window.location.hash.slice(1),
    () => '',
  )
  if (token === undefined) return null // not known yet
  // Until it's paired there's nothing else to set.
  const usual = token ? PARTS[0] : PARTS[PARTS.length - 1]
  const part = PARTS.find((p) => p.id === hash) ?? usual

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[15rem_minmax(0,1fr)] lg:gap-8">
      <nav aria-label="Settings" className="flex min-w-0 flex-col gap-4 lg:sticky lg:top-6">
        <ul className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] sm:-mx-8 sm:px-8 lg:mx-0 lg:flex-col lg:gap-1 lg:px-0">
          {PARTS.map((p) => (
            <li key={p.id} className="shrink-0">
              <a
                href={`#${p.id}`}
                aria-current={p === part ? 'true' : undefined}
                // On a phone the parts scroll sideways: the one he's in comes into sight.
                ref={p === part ? inSight : undefined}
                className={`relative flex min-h-11 items-center gap-3 rounded-2xl border px-4 py-2 transition-colors focus-visible:outline-2 focus-visible:outline-arc lg:px-3 lg:py-3 ${
                  p === part
                    ? 'border-arc/60 bg-arc/12 text-glint shadow-[0_0_24px_-10px_var(--color-arc)]'
                    : 'border-line text-muted hover:text-text lg:border-transparent lg:hover:bg-panel'
                }`}
              >
                <Icon name={p.icon} className="size-5 shrink-0" />
                <span>
                  <span className="block text-sm font-semibold whitespace-nowrap">{p.title}</span>
                  <span className="hidden text-xs text-muted lg:block">{p.about}</span>
                </span>
              </a>
            </li>
          ))}
        </ul>
        <div className="hidden px-3 lg:block">
          <VersionLine />
        </div>
      </nav>
      <div key={part.id} className="min-w-0">
        <h2 className="sr-only">{part.title}</h2>
        {part.body}
      </div>
      <div className="lg:hidden">
        <VersionLine />
      </div>
    </div>
  )
}
