import Link from 'next/link'

const ITEMS = [
  { href: '/habits', title: 'Habits', blurb: 'What you want to keep up, and how it’s going.' },
  {
    href: '/stats',
    title: 'Stats',
    blurb: 'Your numbers: sleep, activity, habits, code and time.',
  },
  {
    href: '/life',
    title: 'Life log',
    blurb: 'Your days: what you finished, focused on and kept up.',
  },
  {
    href: '/about',
    title: 'About you',
    blurb: 'People, likes, goals, belongings: what she knows of your life.',
  },
  {
    href: '/memory',
    title: 'Memory',
    blurb: 'What she knows by heart. Add to it, correct it, or have her forget.',
  },
  {
    href: '/transcripts',
    title: 'Transcripts',
    blurb: 'Write down what’s said in the room, with a summary.',
  },
  { href: '/logs', title: 'Logs', blurb: 'Conversations, tool calls and approvals.' },
  {
    href: '/orb',
    title: 'Orb display',
    blurb: 'Only her, on black: for a spare screen, or a tablet under glass.',
  },
  { href: '/health', title: 'Health', blurb: 'Is she running, and how fast does she answer?' },
  { href: '/settings', title: 'Settings', blurb: 'Accounts, phrases, listening and pairing.' },
] as const

export default function MorePage() {
  return (
    <section className="flex flex-col gap-6 pt-6">
      <h1 className="text-3xl font-bold tracking-tight">More</h1>
      <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {ITEMS.map(({ href, title, blurb }) => (
          <li key={href}>
            <Link
              href={href}
              className="flex h-full flex-col gap-1 frame p-5 transition-colors hover:border-arc focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc"
            >
              <span className="font-semibold">{title}</span>
              <span className="text-sm text-muted">{blurb}</span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  )
}
