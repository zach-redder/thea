'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useRef } from 'react'

import { Icon, type IconName } from '@/components/icons'
import { MiniOrb } from '@/components/mini-orb'
import { ModeSwitcher, StatusButton } from '@/components/status-light'
import { herState } from '@/lib/her-state'
import { useApiToken } from '@/lib/use-api-token'
import { useHerState } from '@/lib/use-her-state'

type Item = { href: string; label: string; icon: IconName }

const MAIN: Item[] = [
  { href: '/', label: 'Talk', icon: 'talk' },
  { href: '/today', label: 'Today', icon: 'today' },
  { href: '/tasks', label: 'Tasks', icon: 'tasks' },
  { href: '/home', label: 'Home', icon: 'home' },
]
const REST: Item[] = [
  { href: '/habits', label: 'Habits', icon: 'habits' },
  { href: '/stats', label: 'Stats', icon: 'stats' },
  { href: '/life', label: 'Life log', icon: 'life' },
  { href: '/about', label: 'About you', icon: 'about' },
  { href: '/memory', label: 'Memory', icon: 'memory' },
  { href: '/transcripts', label: 'Transcripts', icon: 'transcripts' },
  { href: '/logs', label: 'Logs', icon: 'logs' },
  { href: '/health', label: 'Health', icon: 'health' },
  { href: '/settings', label: 'Settings', icon: 'settings' },
]
const MORE: Item = { href: '/more', label: 'More', icon: 'more' }

/** A rail with everything on wide screens; five thumb-reach tabs on phones and tablets. */
export function Nav() {
  const pathname = usePathname()
  const underMore = pathname === '/more' || REST.some((i) => i.href === pathname)

  const { signals, switchTo } = useHerState(useApiToken())
  const her = herState(signals)
  const switcher = useRef<HTMLDialogElement>(null)
  const open = () => switcher.current?.showModal()

  return (
    <>
      <div className="fixed top-[calc(env(safe-area-inset-top)+0.75rem)] right-3 z-20 flex items-center lg:hidden">
        {her && <StatusButton her={her} onOpen={open} className="bg-ink/70 backdrop-blur" />}
        {pathname !== '/' && <MiniOrb />}
      </div>
      {her && (
        <ModeSwitcher ref={switcher} her={her} mode={signals?.mode ?? null} switchTo={switchTo} />
      )}
      <nav
        aria-label="Primary"
        className="fixed inset-x-0 bottom-0 z-10 border-t border-line bg-ink/85 pb-[env(safe-area-inset-bottom)] backdrop-blur-xl lg:inset-y-0 lg:right-auto lg:w-24 lg:overflow-x-hidden lg:overflow-y-auto lg:[scrollbar-width:none] lg:border-t-0 lg:border-r lg:pb-0"
      >
        <div className="hidden min-h-20 flex-col items-center justify-center pt-4 lg:flex">
          <MiniOrb />
          {her && <StatusButton her={her} onOpen={open} />}
        </div>
        <ul className="mx-auto flex h-16 max-w-xl items-stretch justify-around lg:h-auto lg:flex-col lg:gap-1 lg:px-2 lg:pb-4">
          {MAIN.map((item) => (
            <Tab key={item.href} {...item} active={pathname === item.href} />
          ))}
          <Tab {...MORE} active={underMore} className="lg:hidden" />
          <li aria-hidden className="mx-4 my-2 hidden border-t border-line lg:block" />
          {REST.map((item) => (
            <Tab
              key={item.href}
              {...item}
              active={pathname === item.href}
              className="hidden lg:block"
            />
          ))}
        </ul>
      </nav>
    </>
  )
}

function Tab({
  href,
  label,
  icon,
  active,
  className = '',
}: Item & { active: boolean; className?: string }) {
  return (
    <li className={`flex-1 lg:flex-none ${className}`}>
      <Link
        href={href}
        aria-current={active ? 'page' : undefined}
        className={`relative flex h-full flex-col items-center justify-center gap-1 rounded-2xl text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-arc lg:min-h-16 ${
          active ? 'text-glint' : 'text-muted hover:text-text lg:hover:bg-panel'
        }`}
      >
        {/* The lit edge: which page is live. */}
        <span
          aria-hidden
          className={`absolute top-0 h-0.5 w-8 rounded-full bg-arc shadow-[0_0_12px_var(--color-arc)] transition-opacity duration-300 lg:top-1/2 lg:left-0 lg:h-8 lg:w-0.5 lg:-translate-y-1/2 ${
            active ? 'opacity-100' : 'opacity-0'
          }`}
        />
        <Icon name={icon} />
        {label}
      </Link>
    </li>
  )
}
