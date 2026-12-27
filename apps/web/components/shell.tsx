'use client'

import { usePathname } from 'next/navigation'

import { DesktopTalk } from '@/components/desktop-talk'
import { LiveLink } from '@/components/live-link'
import { Nav } from '@/components/nav'
import { ServiceWorker } from '@/components/service-worker'

/** What's around every page. The hologram floats over the PC's screens, and /orb is only her, so there it's nothing at all. */
const BARE = ['/hologram', '/orb']

export function Shell({ children }: { children: React.ReactNode }) {
  if (BARE.includes(usePathname()))
    return (
      <>
        {children}
        <LiveLink />
        <DesktopTalk />
      </>
    )
  return (
    <>
      <Nav />
      <main className="flex min-h-dvh flex-col px-4 pt-[env(safe-area-inset-top)] pb-[calc(var(--dock)+1.5rem)] sm:px-8 lg:pl-32 xl:pr-10 xl:pl-34">
        {children}
      </main>
      <LiveLink />
      <DesktopTalk />
      <ServiceWorker />
    </>
  )
}
