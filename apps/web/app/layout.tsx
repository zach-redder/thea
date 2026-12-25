import type { Metadata, Viewport } from 'next'
import { JetBrains_Mono, Space_Grotesk } from 'next/font/google'

import { DesktopTalk } from '@/components/desktop-talk'
import { LiveLink } from '@/components/live-link'
import { Nav } from '@/components/nav'
import { ServiceWorker } from '@/components/service-worker'

import './globals.css'

const grotesk = Space_Grotesk({ subsets: ['latin'], variable: '--font-grotesk' })
const jetbrains = JetBrains_Mono({ subsets: ['latin'], variable: '--font-jetbrains' })

export const metadata: Metadata = {
  title: 'THEA',
  description: 'Your personal assistant.',
  manifest: '/manifest.webmanifest',
  appleWebApp: { capable: true, title: 'THEA', statusBarStyle: 'black-translucent' },
  icons: { icon: '/icon.svg?v=2', apple: '/apple-icon.png?v=2' },
}

export const viewport: Viewport = {
  themeColor: '#050b16',
  width: 'device-width',
  initialScale: 1,
  viewportFit: 'cover',
  interactiveWidget: 'resizes-content', // the keyboard shrinks the page instead of covering the message box
}

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${grotesk.variable} ${jetbrains.variable}`}>
      <body className="min-h-dvh font-sans antialiased">
        <Nav />
        <main className="flex min-h-dvh flex-col px-4 pt-[env(safe-area-inset-top)] pb-[calc(var(--dock)+1.5rem)] sm:px-8 lg:pl-32 xl:pr-10 xl:pl-34">
          {children}
        </main>
        <LiveLink />
        <DesktopTalk />
        <ServiceWorker />
      </body>
    </html>
  )
}
