'use client'

import { useState, type CSSProperties } from 'react'

import { useDrag } from '@/components/hologram/use-drag'
import { Icon, type IconName } from '@/components/icons'
import { Orb } from '@/components/orb'
import { Light } from '@/components/status-light'
import type { Mode } from '@/lib/api-client'
import type { Conversation } from '@/lib/conversation'
import { resting, statusLine } from '@/lib/ears'
import { MODES, type HerState } from '@/lib/her-state'
import type { Point, Screen } from '@/lib/hologram'
import { far, type Job } from '@/lib/jobs'
import { capital } from '@/lib/learned'

const REACH = 112 // from the middle of the orb to the controls
const TURN = Math.PI / 180
const SPREAD = 30 * TURN
// The fan leaves room for the line of text under the orb: how far it may come down on either side.
const LOWEST = 35 * TURN
const ORB = 156

export type Control = { icon: IconName; label: string; lit?: boolean; press: () => void }

/** The orb on the PC's screen: tap it to talk, drag it anywhere, point at it for the controls. */
export function Dock({
  box,
  at,
  screen,
  talk,
  her,
  controls,
  line,
  jobs,
  asking,
  protocol,
  focus,
  needs,
  told,
  open,
  waking,
  away,
  camera,
  eyes,
  onOpen,
  onHold,
  onMove,
  onDrop,
  onTap,
  onMode,
  onTune,
}: {
  /** Moves with the mouse without waiting for `at`. */
  box: React.Ref<HTMLDivElement>
  at: Point
  screen: Screen
  talk: Conversation
  her: HerState | null
  controls: Control[]
  /** What she's doing, in a few words. */
  line: string | null
  /** The ones she's working on. */
  jobs: Job[]
  asking: boolean
  /** Movie night, focus: what's on until he ends it. */
  protocol: string | null
  /** The session he's in and the time it has left. */
  focus: string | null
  /** Why she only answers to her name now. */
  needs: string | null
  /** That has just changed, so say it without being asked. */
  told: boolean
  /** The pointer is on it. */
  open: boolean
  waking: boolean
  /** She's at the menu under the mouse, or on her way there or back. */
  away: 'there' | 'moving' | null
  /** She's looking at his hands. */
  camera: boolean
  /** The camera in the room is on. */
  eyes: boolean
  onOpen: (open: boolean) => void
  onHold: (held: boolean) => void
  onMove: (to: Point) => void
  onDrop: (to: Point, speed: Point) => void
  onTap: () => void
  onMode: (mode: Mode) => void
  onTune: () => void
}) {
  const [label, setLabel] = useState<string | null>(null)
  const [modes, setModes] = useState(false)
  const [taps, setTaps] = useState(0)
  const drag = useDrag({
    at,
    onHold,
    onMove,
    onDrop,
    onTap: () => {
      setTaps((n) => n + 1)
      onTap()
    },
  })
  const dim = resting(talk.her) || her?.state === 'crashed'

  const all: (Control & { light?: HerState['state'] })[] = modes
    ? [
        ...MODES.map((m) => ({
          icon: 'talk' as const,
          light: m.value,
          label: m.label,
          lit: talk.her === m.value,
          press: () => {
            onMode(m.value)
            setModes(false)
          },
        })),
        { icon: 'settings', label: 'Keys and mouse', press: onTune },
      ]
    : [
        ...controls,
        {
          icon: 'more',
          light: her?.state,
          label: `${her?.label ?? 'Her mode'}. Change it`,
          press: () => setModes(true),
        },
      ]

  // The controls face the middle of the screen, so they never end up over its edge. The text goes underneath,
  // or above when she's at the top of the screen; `down` turns everything around then.
  const down = at.y < screen.top + 190 ? -1 : 1
  let towards = Math.atan2(
    down * (screen.top + screen.height / 2 - at.y),
    screen.left + screen.width / 2 - at.x,
  )
  if (towards > Math.PI / 2) towards -= 2 * Math.PI
  const spread = Math.min(SPREAD, (Math.PI + 2 * LOWEST) / Math.max(1, all.length - 1))
  const whole = spread * (all.length - 1)
  const first = Math.max(-Math.PI - LOWEST, Math.min(LOWEST - whole, towards - whole / 2))
  const engaged = focus ?? (protocol && capital(protocol))
  const mark = engaged && !open && !away
  const says =
    (open && label) ||
    line ||
    (open ? (her?.state === 'crashed' ? her.detail : (needs ?? statusLine(talk))) : null) ||
    (told && needs)

  return (
    <div
      ref={box}
      className={`dock ${away ? 'fly' : ''}`}
      style={{ transform: `translate(${at.x}px, ${at.y}px)` }}
      onPointerEnter={() => onOpen(true)}
      onPointerLeave={() => {
        onOpen(false)
        setModes(false)
        setLabel(null)
      }}
    >
      {/* Keeps the pointer "on it" on the way from the orb to a control. */}
      {open && (
        <span data-solid aria-hidden className="absolute -top-36 -left-36 size-72 rounded-full" />
      )}
      <div
        className={`absolute ${waking ? 'wake' : ''}`}
        style={{ width: ORB, height: ORB, left: -ORB / 2, top: -ORB / 2 }}
      >
        <span
          aria-hidden
          className="absolute inset-[4%] rounded-full bg-radial from-(--deep) from-30% via-(--deep)/70 via-56% to-transparent to-72%"
        />
        <Orb
          calm
          state={talk.orb}
          helpers={jobs.length}
          asking={asking}
          className={`size-full transition-[opacity,filter] duration-1000 ${dim ? 'opacity-45 saturate-50' : ''}`}
        />
        {(open || waking || away || talk.orb !== 'idle') && <Marks />}
        {waking && <Assembling />}
        {taps > 0 && <span key={taps} aria-hidden className="pulse ripple" />}
        <button
          type="button"
          data-orb
          data-solid={away ? undefined : true}
          aria-label="Talk to THEA. Drag to move her"
          className="absolute inset-[14%] cursor-grab touch-none rounded-full focus-visible:outline-2 focus-visible:outline-arc active:cursor-grabbing"
          onKeyDown={(e) => {
            if (e.key !== 'Enter' && e.key !== ' ') return
            e.preventDefault()
            onTap()
          }}
          {...drag}
        />
        {jobs.length > 0 && <Progress jobs={jobs} />}
        {jobs.map((job, i) => (
          <span
            key={job.id}
            aria-hidden
            className="turn pointer-events-none absolute -inset-1 [transform-box:border-box]"
            style={{ '--turn': `${5 + i * 1.7}s`, animationDelay: `${-i * 1.3}s` } as CSSProperties}
          >
            <span className="absolute top-0 left-1/2 size-2.5 rounded-full bg-glint shadow-[0_0_14px_3px_var(--color-arc)]" />
          </span>
        ))}
        {engaged && <Engaged key={focus ? 'focus' : protocol} />}
        {(camera || eyes) && (
          <span className="absolute bottom-3 left-3 grid size-7 place-items-center rounded-full bg-arc text-ink shadow-[0_0_16px_var(--color-arc)]">
            <Icon name={camera ? 'hand' : 'eye'} className="size-4" />
          </span>
        )}
        {!open && talk.her === 'active' && !talk.ears && (
          <span className="absolute right-3 bottom-3 grid size-7 place-items-center rounded-full bg-ink/85 text-muted">
            <Icon name="micOff" className="size-4" />
          </span>
        )}
      </div>
      {open &&
        all.map((c, i) => {
          const angle = first + i * spread
          const [x, y] = [Math.cos(angle) * REACH, down * Math.sin(angle) * REACH]
          return (
            <button
              key={`${modes}${c.label}`}
              type="button"
              data-solid
              aria-label={c.label}
              aria-pressed={c.lit}
              onClick={c.press}
              onPointerEnter={() => setLabel(c.label)}
              onPointerLeave={() => setLabel(null)}
              className={`control absolute -m-5.5 grid size-11 place-items-center rounded-full border transition-colors focus-visible:outline-2 focus-visible:outline-arc ${
                c.lit
                  ? 'border-glint bg-arc text-ink shadow-[0_0_20px_var(--color-arc)]'
                  : 'border-arc/60 bg-(--deep)/90 text-glint shadow-[0_0_16px_-2px_var(--color-arc)] hover:border-glint hover:bg-(--color-line)'
              }`}
              style={
                {
                  left: x,
                  top: y,
                  '--x': `${x}px`,
                  '--y': `${y}px`,
                  animationDelay: `${i * 24}ms`,
                } as CSSProperties
              }
            >
              {c.light ? <Light state={c.light} /> : <Icon name={c.icon} className="size-5" />}
            </button>
          )
        })}
      {mark && !says && (
        <p
          className={`pointer-events-none absolute w-max -translate-x-1/2 text-sm font-medium text-glint/90 [animation:appear_600ms_ease-out_both] ${down === 1 ? 'top-22' : 'bottom-22'}`}
        >
          {engaged}
        </p>
      )}
      {says && away !== 'there' && (
        <p
          role="status"
          className={`pointer-events-none absolute w-max max-w-64 -translate-x-1/2 rounded-full bg-(--deep)/85 px-3.5 py-1 text-center text-sm font-medium shadow-[0_0_18px_4px_color-mix(in_oklab,var(--deep)_75%,transparent)] ${
            her?.state === 'crashed' && !label && !line ? 'text-alert' : 'text-glint'
          } ${down === 1 ? 'top-24' : 'bottom-24'}`}
        >
          {says}
        </p>
      )}
    </div>
  )
}

/** Rings of light that close around her as she appears. */
function Assembling() {
  return (
    <svg
      viewBox="0 0 200 200"
      className="pointer-events-none absolute -inset-3"
      fill="none"
      aria-hidden
    >
      {['50 20 90 40 60 100', '120 60 30 150', '20 25'].map((dashes, i) => (
        <circle
          key={dashes}
          cx="100"
          cy="100"
          r={94 - i * 11}
          pathLength={360}
          strokeWidth={i === 1 ? 3 : 1.5}
          strokeDasharray={dashes}
          className="ring-in stroke-glint"
          style={
            { '--spin': `${i % 2 ? 200 : -240}deg`, animationDelay: `${i * 90}ms` } as CSSProperties
          }
        />
      ))}
    </svg>
  )
}

/** How far each background job is: an arc of its own around her, filling up. */
function Progress({ jobs }: { jobs: Job[] }) {
  return (
    <svg
      viewBox="0 0 200 200"
      className="pointer-events-none absolute -inset-3 -rotate-90"
      fill="none"
      aria-hidden
    >
      {jobs.map((job, i) => (
        <g key={job.id} strokeWidth="3.5" strokeLinecap="round">
          <circle cx="100" cy="100" r={84 - i * 6} className="stroke-line/60" />
          <circle
            cx="100"
            cy="100"
            r={84 - i * 6}
            pathLength={1}
            strokeDasharray={`${far(job) ?? 0.04} 1`}
            className="stroke-glint transition-[stroke-dasharray] duration-1000"
          />
        </g>
      ))}
    </svg>
  )
}

/** Six sides that lock around her while a protocol is on. */
function Engaged() {
  return (
    <svg
      viewBox="0 0 200 200"
      className="pointer-events-none absolute -inset-3"
      fill="none"
      aria-hidden
    >
      <path
        d="M100 12 176.2 56v88L100 188 23.8 144V56z"
        pathLength={360}
        strokeWidth="2"
        strokeDasharray="36 24"
        strokeDashoffset="18"
        className="lock-in stroke-glint/80"
      />
    </svg>
  )
}

/** The ring of marks around her while she's at it or being looked at. */
function Marks() {
  return (
    <svg
      viewBox="0 0 200 200"
      className="pointer-events-none absolute -inset-3 [animation:appear_400ms_ease-out_both]"
      fill="none"
      aria-hidden
    >
      <circle
        cx="100"
        cy="100"
        r="96"
        strokeWidth="5"
        strokeDasharray="1 5.03"
        className="turn stroke-arc/70"
        style={{ '--turn': '60s' } as CSSProperties}
      />
      <circle
        cx="100"
        cy="100"
        r="90"
        pathLength={360}
        strokeWidth="1.5"
        strokeDasharray="70 50 20 40 110 70"
        className="turn stroke-glint"
        style={{ '--turn': '14s', animationDirection: 'reverse' } as CSSProperties}
      />
    </svg>
  )
}
