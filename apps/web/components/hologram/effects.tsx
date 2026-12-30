'use client'

import { useEffect, useRef, useState, type CSSProperties } from 'react'

import { on, type Act, type Box } from '@/lib/layer'

type Mark = { id: number; for: number } & (
  | { kind: 'pulse'; x: number; y: number }
  | { kind: 'trail'; x: number; y: number; toX: number; toY: number }
  | { kind: 'keys'; x: number; y: number; keys: string[] }
  | { kind: 'letters'; x: number; y: number; count: number }
  | { kind: 'sweep'; box: Box }
  | { kind: 'bracket'; box: Box; leaving: boolean }
)
type NewMark = Mark extends infer M ? (M extends Mark ? Omit<M, 'id'> : never) : never

const MOST_LETTERS = 28
const FADE_MS = 450

const place = ({ left, top, width, height }: Box): CSSProperties => ({ left, top, width, height })

/** Light where she's at work: the screen that's hers, her pointer, clicks, keys, the window she takes hold of. */
export function Effects() {
  const [hands, setHands] = useState<{ box: Box; over: boolean } | null>(null)
  const [at, setAt] = useState<{ x: number; y: number } | null>(null)
  const [marks, setMarks] = useState<Mark[]>([])
  const here = useRef<{ x: number; y: number } | null>(null)
  const made = useRef(0)

  useEffect(() => {
    const timers = new Set<ReturnType<typeof setTimeout>>()
    const later = (what: () => void, ms: number) => {
      const timer = setTimeout(() => {
        timers.delete(timer)
        what()
      }, ms)
      timers.add(timer)
    }
    // Timers, not the ends of animations: with reduced motion there are none.
    const mark = (next: NewMark) => {
      const id = made.current++
      setMarks((all) => [...all.slice(-24), { ...next, id }])
      later(() => setMarks((all) => all.filter((m) => m.id !== id)), next.for)
    }
    const go = (x: number, y: number) => {
      const from = here.current
      if (from && Math.hypot(from.x - x, from.y - y) > 40)
        mark({ kind: 'trail', ...from, toX: x, toY: y, for: 620 })
      here.current = { x, y }
      setAt({ x, y })
    }
    let working = 0
    const stop = on<Act>('act', (act) => {
      switch (act.do) {
        case 'hands':
          working++
          here.current = null
          setAt(null)
          return setHands({ box: act.screen, over: false })
        case 'hands_off': {
          const run = working
          setHands((h) => h && { ...h, over: true })
          return later(() => {
            if (run !== working) return // she has started on something else
            setHands(null)
            setAt(null)
            here.current = null
          }, FADE_MS)
        }
        case 'move':
          return go(act.x, act.y)
        case 'click':
          go(act.x, act.y)
          mark({ kind: 'pulse', x: act.x, y: act.y, for: 660 })
          if (act.how === 'twice')
            later(() => mark({ kind: 'pulse', x: act.x, y: act.y, for: 660 }), 130)
          return
        case 'press':
        case 'type': {
          if (!here.current) return
          const spot = { x: here.current.x, y: here.current.y }
          if (act.do === 'press')
            return mark({ kind: 'keys', ...spot, keys: act.keys.split('+'), for: 900 })
          return mark({ kind: 'letters', ...spot, count: act.letters, for: 1200 })
        }
        case 'look':
          if (act.screen) mark({ kind: 'sweep', box: act.screen, for: 920 })
          return
        case 'window':
          if (act.screen)
            mark({
              kind: 'bracket',
              box: act.screen,
              leaving: Boolean(act.leaving),
              for: act.leaving ? 620 : 1500,
            })
      }
    })
    return () => {
      stop()
      timers.forEach(clearTimeout)
    }
  }, [])

  return (
    <div aria-hidden className="pointer-events-none absolute inset-0">
      {hands && <div className={`edge ${hands.over ? 'gone' : ''}`} style={place(hands.box)} />}
      {marks.map((m) => (
        <Drawn key={m.id} mark={m} />
      ))}
      {at && (
        <svg
          className={`presence size-12 overflow-visible ${hands?.over ? 'gone' : ''}`}
          style={{ transform: `translate(${at.x - 24}px, ${at.y - 24}px)` }}
          viewBox="0 0 48 48"
          fill="none"
        >
          <circle cx="24" cy="24" r="23" className="fill-arc/20" />
          <circle cx="24" cy="24" r="20" strokeWidth="1.5" className="stroke-arc" />
          <circle
            cx="24"
            cy="24"
            r="15"
            strokeWidth="2.5"
            strokeDasharray="14 17.4"
            className="turn stroke-glint"
            style={{ '--turn': '2.4s' } as CSSProperties}
          />
        </svg>
      )}
    </div>
  )
}

function Drawn({ mark: m }: { mark: Mark }) {
  switch (m.kind) {
    case 'pulse':
      return <span className="pulse" style={{ left: m.x, top: m.y }} />
    case 'trail':
      return (
        <svg className="absolute inset-0 size-full">
          <line x1={m.x} y1={m.y} x2={m.toX} y2={m.toY} className="trail" />
        </svg>
      )
    case 'keys':
      return (
        <span className="key absolute flex gap-1.5" style={{ left: m.x + 34, top: m.y - 18 }}>
          {m.keys.map((k, i) => (
            <kbd
              key={i}
              className="rounded-md border border-arc/70 bg-ink/85 px-2.5 py-1 font-sans text-sm font-medium text-glint capitalize shadow-[0_0_18px_-2px_var(--color-arc)]"
            >
              {k}
            </kbd>
          ))}
        </span>
      )
    case 'letters':
      return (
        <span
          className="absolute flex h-7 items-end gap-0.75 rounded-full bg-ink/70 px-3 py-1.5"
          style={{ left: m.x + 34, top: m.y - 14 }}
        >
          {Array.from({ length: Math.min(m.count, MOST_LETTERS) }, (_, i) => (
            <span
              key={i}
              className="beat w-0.75 rounded-full bg-glint"
              style={{
                height: 6 + ((i * 5) % 11),
                animationDelay: `${i * 28}ms`,
                animationDuration: '240ms',
              }}
            />
          ))}
        </span>
      )
    case 'sweep':
      return <span className="sweep" style={place(m.box)} />
    case 'bracket':
      return (
        <span className="bracket" data-leaving={m.leaving || undefined} style={place(m.box)}>
          {[
            'top-0 left-0 border-t-2 border-l-2',
            'top-0 right-0 border-t-2 border-r-2',
            'bottom-0 left-0 border-b-2 border-l-2',
            'right-0 bottom-0 border-r-2 border-b-2',
          ].map((corner) => (
            <span
              key={corner}
              className={`absolute size-10 border-glint drop-shadow-[0_0_6px_var(--color-arc)] ${corner}`}
            />
          ))}
        </span>
      )
  }
}
