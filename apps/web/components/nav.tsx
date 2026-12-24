'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'

import { MiniOrb } from '@/components/mini-orb'

// Five tabs: what you'd want one thumb-tap away. Everything else lives under More.
const LINKS = [
  { href: '/', label: 'Talk', also: [] },
  { href: '/today', label: 'Today', also: [] },
  { href: '/habits', label: 'Habits', also: [] },
  { href: '/home', label: 'Home', also: [] },
  {
    href: '/more',
    label: 'More',
    also: ['/stats', '/life', '/memory', '/logs', '/health', '/settings'],
  },
] as const

/** Top bar on desktop, bottom tab bar on phones (thumb reach). */
export function Nav() {
  const pathname = usePathname()

  return (
    <>
      {/* On phones the orb floats top right. It can't live inside the bar: its blur would anchor it there. */}
      {pathname !== '/' && (
        <div className="fixed top-[calc(env(safe-area-inset-top)+1rem)] right-4 z-20 sm:hidden">
          <MiniOrb />
        </div>
      )}
      <nav
        aria-label="Primary"
        className="fixed inset-x-0 bottom-0 z-10 border-t border-line bg-ink/90 pb-[env(safe-area-inset-bottom)] backdrop-blur sm:static sm:border-0 sm:bg-transparent sm:py-6"
      >
        <div className="mx-auto flex max-w-5xl items-center justify-around sm:justify-between sm:px-0">
          <span className="hidden text-lg font-bold tracking-[0.3em] text-arc sm:block">THEA</span>
          {pathname !== '/' && (
            <div className="hidden sm:order-last sm:block">
              <MiniOrb />
            </div>
          )}
          <ul className="flex w-full justify-around sm:w-auto sm:gap-2">
            {LINKS.map(({ href, label, also }) => {
              const active = pathname === href || (also as readonly string[]).includes(pathname)
              return (
                <li key={href}>
                  <Link
                    href={href}
                    aria-current={active ? 'page' : undefined}
                    className={`flex min-h-11 min-w-11 items-center justify-center rounded-full px-3 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc sm:px-4 ${
                      active ? 'bg-panel text-text' : 'text-muted hover:text-text'
                    }`}
                  >
                    {label}
                  </Link>
                </li>
              )
            })}
          </ul>
        </div>
      </nav>
    </>
  )
}
