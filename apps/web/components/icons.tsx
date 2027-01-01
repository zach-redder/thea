import type { SVGProps } from 'react'

// One hand: 24px grid, 1.6 stroke, round ends. Paths only; colour comes from the text around them.
const PATHS = {
  talk: 'M12 3v18M7.5 7.5v9M16.5 7.5v9M3 10.5v3M21 10.5v3',
  today: 'M12 3a9 9 0 1 0 9 9M12 7v5l3.5 2M16.5 3.6a9 9 0 0 1 3.9 3.9',
  tasks: 'M4 6.5l1.5 1.5L8.5 5M12 6.5h8M4 12.5l1.5 1.5L8.5 11M12 12.5h8M5 18.5h2M12 18.5h8',
  habits: 'M4 12.5l4.5 4.5L20 6M20 12v0a8 8 0 1 1-5-7.4',
  home: 'M3.5 11.5 12 4l8.5 7.5M6 9.5V20h12V9.5M10 20v-5.5h4V20',
  stats: 'M4 20V10M9.3 20V4M14.6 20v-7M20 20V8',
  life: 'M6 3v18M6 7h7M6 12h12M6 17h9',
  about: 'M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8M4.5 20.5a7.5 7.5 0 0 1 15 0',
  memory: 'M12 4v4M12 16v4M4 12h4M16 12h4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8',
  transcripts: 'M6 3.5h9l3.5 3.5v13.5H6zM9 10h6.5M9 13.5h6.5M9 17h3.5',
  logs: 'M5 5h14v10H10l-5 4zM9 9h6M9 12h4',
  health: 'M3 12h4l2.5-7 5 14 2.5-7h4',
  settings: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5',
  more: 'M5 12h.01M12 12h.01M19 12h.01',
  mic: 'M12 3.5a3 3 0 0 0-3 3V12a3 3 0 0 0 6 0V6.5a3 3 0 0 0-3-3M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3',
  send: 'M12 20V5M5.5 11.5 12 5l6.5 6.5',
  stop: 'M7 7h10v10H7z',
  bell: 'M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15zM10 20.5h4',
  sound: 'M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9a4 4 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11',
  silent: 'M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM16 9.5l5 5M21 9.5l-5 5',
  micOff:
    'M9 6.5a3 3 0 0 1 6 0V11M9 9.5V12a3 3 0 0 0 4.6 2.5M5.5 11.5a6.5 6.5 0 0 0 10.3 5.3M12 18v3M4 4l16 16',
  type: 'M4 7.5h16v9H4zM7.5 10.5h.01M12 10.5h.01M16.5 10.5h.01M8.5 13.5h7',
  open: 'M4 5h16v14H4zM4 9.5h16M13 13h3M16 13v3',
  hide: 'M3 12s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6M4 20 20 4',
  close: 'M6 6l12 12M18 6 6 18',
  eye: 'M3 12s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6M12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5',
  hand: 'M8 13V6.5a1.5 1.5 0 0 1 3 0V11M11 10.5V4.5a1.5 1.5 0 0 1 3 0V11M14 11V6a1.5 1.5 0 0 1 3 0v8a6.5 6.5 0 0 1-6.5 6.5c-3 0-4.3-1.6-5.6-4L3.4 13.6a1.5 1.5 0 0 1 2.5-1.6L8 14.5',
  clear: 'M4 7h10M4 12h7M4 17h5M15 13l5 5M20 13l-5 5',
  moon: 'M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10',
  protocol: 'M12 3.5 19.5 8v8L12 20.5 4.5 16V8zM12 8.5l3 1.8v3.4l-3 1.8-3-1.8v-3.4z',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  workshop: 'M4 4.5h6.5V10H4zM14 3.5h6v8h-6zM3.5 13.5h7v7h-7zM14 15h6.5v5H14z',
  jobs: 'M12 3.5a8.5 8.5 0 1 1-7.4 4.3M12 7.5V12l3 2.5M4 3.5v4.5h4.5',
  down: 'M12 5v14M5.5 12.5 12 19l6.5-6.5',
  chevron: 'M6 9.5l6 6 6-6',
  calendar: 'M4 6.5h16V20H4zM4 10.5h16M8.5 3.5v5M15.5 3.5v5',
  focus: 'M12 6a6 6 0 1 0 0 12 6 6 0 0 0 0-12M12 2.5V6M12 18v3.5M2.5 12H6M18 12h3.5M12 12h.01',
  account:
    'M9.5 14.5l5-5M8 11l-2.5 2.5a3.5 3.5 0 0 0 5 5L13 16M11 8l2.5-2.5a3.5 3.5 0 0 1 5 5L16 13',
  device: 'M4 5h16v11H4zM9 20h6M12 16v4',
} as const

export type IconName = keyof typeof PATHS

export function Icon({ name, ...rest }: { name: IconName } & SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={name === 'more' ? 3 : 1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      className="size-6"
      {...rest}
    >
      <path d={PATHS[name]} />
    </svg>
  )
}
