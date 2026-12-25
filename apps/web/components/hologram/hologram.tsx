'use client'

import { useCallback, useEffect, useRef, useState } from 'react'

import { ApprovalCard } from '@/components/approval-card'
import { Composer } from '@/components/composer'
import { Dock, type Control } from '@/components/hologram/dock'
import { Effects } from '@/components/hologram/effects'
import { Float } from '@/components/hologram/float'
import { Instrument } from '@/components/hologram/instruments'
import { Transcript } from '@/components/transcript'
import { theaApi, type Mode, type PendingApproval } from '@/lib/api-client'
import { conversation, useConversation, type Conversation } from '@/lib/conversation'
import { herState, lookAgain } from '@/lib/her-state'
import {
  add,
  arrange,
  expire,
  fromLive,
  fromNote,
  glide,
  home,
  screenAt,
  show,
  staysFor,
  roomySide,
  type Item,
  type Point,
  type Screen,
  type Size,
} from '@/lib/hologram'
import { hide, inHologram, keys, on, openDashboard, ready, solid, type Act } from '@/lib/layer'
import { play } from '@/lib/sound'
import { useApiToken } from '@/lib/use-api-token'
import { errorText } from '@/lib/use-loaded'
import { useHerState } from '@/lib/use-her-state'

const PLACE_KEY = 'thea.hologram_place'
const WOKEN_KEY = 'thea.hologram_woken'
const TOUCH_EVERY_MS = 120
const TICK_MS = 400
const FOLD_MS = 340
const LINE_MS = 4_500
const WAKE_MS = 1_700
// A click already on its way when a question appears can't be the answer.
const ARM_MS = 700

const wholePage = (): Screen => ({
  left: 0,
  top: 0,
  width: window.innerWidth,
  height: window.innerHeight,
  main: true,
})

function savedPlace(): Point | null {
  try {
    const at = JSON.parse(localStorage.getItem(PLACE_KEY) ?? 'null') as Point | null
    return at && Number.isFinite(at.x) && Number.isFinite(at.y) ? at : null
  } catch {
    return null
  }
}

/** THEA over the PC's screens. At rest only her orb; everything else unfolds from it and folds back into it. */
export function Hologram() {
  const talk = useConversation()
  const { signals, switchTo } = useHerState(useApiToken())
  const [screens, setScreens] = useState<Screen[] | null>(null)
  const [orb, setOrb] = useState<Point>({ x: 0, y: 0 })
  const [items, setItems] = useState<Item[]>([])
  const [leaving, setLeaving] = useState<ReadonlySet<string>>(new Set())
  const [sizes, setSizes] = useState<Record<string, Size>>({})
  const [places, setPlaces] = useState<Record<string, Point>>({}) // of the chat, her words and questions
  const [chat, setChat] = useState(false)
  const [open, setOpen] = useState(false)
  const [waking, setWaking] = useState(false)
  const [dashboard, setDashboard] = useState(false)
  const [doing, setDoing] = useState<string | null>(null)
  const [helpers, setHelpers] = useState<string[]>([])
  const held = useRef(false)
  const watched = useRef<string | null>(null)
  const said = useCaption(talk)

  const put = useCallback((next: Item | null) => {
    if (next) setItems((all) => add(all, next, Date.now()))
  }, [])

  const fold = useCallback((ids: string[]) => {
    setLeaving((now) => new Set([...now, ...ids]))
    setTimeout(() => {
      setItems((all) => all.filter((i) => !ids.includes(i.id)))
      setLeaving((now) => new Set([...now].filter((id) => !ids.includes(id))))
    }, FOLD_MS)
  }, [])

  // The app says where the screens are; in a browser it's just this page.
  useEffect(() => {
    let gone = false
    const settle = (found: Screen[] | null) => {
      if (gone) return
      const list = found?.length ? found : [wholePage()]
      setScreens(list)
      setOrb(home(savedPlace(), list))
    }
    void ready().then((found) => {
      settle(found)
      if (gone || sessionStorage.getItem(WOKEN_KEY)) return
      sessionStorage.setItem(WOKEN_KEY, '1')
      setWaking(true)
      setTimeout(() => {
        setWaking(false)
        put(show({ kind: 'instrument', name: 'day' }, Date.now()))
        put(show({ kind: 'instrument', name: 'pc' }, Date.now()))
      }, WAKE_MS)
    })
    const stop = on<Screen[]>('screens', settle)
    return () => {
      gone = true
      stop()
    }
  }, [put])

  // What there is to show.
  useEffect(() => {
    let quiet: ReturnType<typeof setTimeout> | undefined
    const stops = [
      conversation.overhear((event) => {
        if (event.type === 'helpers') setHelpers(event.tasks)
        const next = fromLive(event, Date.now())
        if (next?.shape.kind === 'saved') play('confirm')
        put(next)
      }),
      on<{ title: string; body: string; tag: string }>('note', (note) => {
        const next = fromNote(note, Date.now())
        if (next) play('attention')
        put(next)
      }),
      on<Act>('act', (act) => {
        if (!('text' in act) || !act.text) return
        clearTimeout(quiet)
        setDoing(act.text)
        quiet = setTimeout(() => setDoing(null), LINE_MS)
      }),
      on<boolean>('dashboard', setDashboard),
      on<boolean>('over', (over) => {
        // The page isn't told when the pointer leaves for a window underneath.
        if (over) return
        setOpen(false)
        watched.current = null
      }),
    ]
    return () => {
      clearTimeout(quiet)
      stops.forEach((stop) => stop())
    }
  }, [put])

  const latest = useRef(items)
  useEffect(() => {
    latest.current = items
  }, [items])
  useEffect(() => {
    const timer = setInterval(() => {
      const left = expire(latest.current, Date.now(), watched.current)
      if (left !== latest.current)
        fold(latest.current.filter((i) => !left.includes(i)).map((i) => i.id))
    }, TICK_MS)
    return () => clearInterval(timer)
  }, [fold])

  // Which parts the mouse can touch. All of it while something is being dragged.
  const touchable = useRef('')
  const sayWhatsSolid = useCallback(() => {
    const parts = held.current
      ? [{ x: 0, y: 0, width: window.innerWidth, height: window.innerHeight }]
      : [...document.querySelectorAll('[data-solid]')].map((el) => {
          const { x, y, width, height } = el.getBoundingClientRect()
          return { x, y, width, height }
        })
    const now = JSON.stringify(parts)
    if (now === touchable.current) return
    touchable.current = now
    solid(parts)
  }, [])
  useEffect(() => {
    if (!inHologram()) return
    const timer = setInterval(sayWhatsSolid, TOUCH_EVERY_MS)
    return () => clearInterval(timer)
  }, [sayWhatsSolid])
  const hold = useCallback(
    (on: boolean) => {
      held.current = on
      sayWhatsSolid()
    },
    [sayWhatsSolid],
  )

  if (!screens) return <div data-layer className="fixed inset-0" />

  const screen = screenAt(orb, screens)
  const side = roomySide(orb, screen)
  const her = herState(signals)
  const working = talk.orb === 'thinking' || talk.orb === 'speaking'

  const closeChat = () => {
    setChat(false)
    keys(false)
  }
  const controls: Control[] = [
    ...(working
      ? [{ icon: 'stop', label: 'Stop', press: () => void conversation.stopTurn() } as const]
      : []),
    {
      icon: talk.ears ? 'mic' : 'micOff',
      label: talk.ears ? 'Mute the microphone' : 'Turn the microphone on',
      lit: talk.ears,
      press: () => {
        const ears = !talk.ears
        play(ears ? 'listen' : 'dismiss')
        theaApi
          .setListening(ears)
          .then(() => conversation.know({ ears }))
          .catch((err: unknown) => setDoing(errorText(err)))
          .finally(lookAgain)
      },
    },
    {
      icon: 'type',
      label: chat ? 'Close the chat' : 'Type to her',
      lit: chat,
      press: () => {
        if (chat) return closeChat()
        setChat(true)
        keys(true)
      },
    },
    {
      icon: 'today',
      label: 'Your day',
      press: () => put(show({ kind: 'instrument', name: 'day' }, Date.now())),
    },
    {
      icon: 'health',
      label: 'This computer',
      press: () => put(show({ kind: 'instrument', name: 'pc' }, Date.now())),
    },
    { icon: 'open', label: 'Open the dashboard', press: openDashboard },
    { icon: 'hide', label: 'Hide. The tray icon brings her back', press: hide },
  ]

  type Slot = { id: string; at?: Point; node: React.ReactNode; close: () => void }
  const own = (id: string, node: React.ReactNode, close: () => void): Slot => ({
    id,
    at: places[id],
    node,
    close,
  })
  // The dashboard shows the conversation itself while it's in front.
  const elsewhere = dashboard || chat
  const slots: Slot[] = [
    ...(chat ? [own('chat', <Chat talk={talk} onClose={closeChat} />, closeChat)] : []),
    ...(elsewhere
      ? []
      : talk.approvals.map((a) =>
          own(
            `ask-${a.approvalId}`,
            <Question approval={a} talk={talk} />,
            () => void conversation.decide(a, false),
          ),
        )),
    ...(said.lines && !elsewhere
      ? [own('caption', <Caption {...said.lines} activity={talk.activity} />, said.dismiss)]
      : []),
    ...items
      .filter((i) => !(dashboard && i.shape.kind === 'words'))
      .map((i) => ({
        id: i.id,
        at: i.at,
        node: <Instrument shape={i.shape} onDone={() => fold([i.id])} />,
        close: () => fold([i.id]),
      })),
  ]
  const loose = slots.filter((s) => !s.at)
  const spots = arrange(
    loose.map((s) => sizes[s.id] ?? { width: 320, height: 160 }),
    orb,
    screen,
  )
  const move = (id: string, at: Point | undefined) => {
    if (items.some((i) => i.id === id))
      setItems((all) => all.map((i) => (i.id === id ? { ...i, at } : i)))
    else
      setPlaces((all) => {
        const rest = { ...all }
        if (at) rest[id] = at
        else delete rest[id]
        return rest
      })
  }

  return (
    <div data-layer className="fixed inset-0 overflow-hidden text-text">
      <Effects />
      <svg className="pointer-events-none absolute inset-0 size-full" aria-hidden>
        {slots.map((s) => {
          const at = s.at ?? spots[loose.indexOf(s)]
          const size = sizes[s.id]
          if (!size || leaving.has(s.id)) return null
          const right = at.x + size.width / 2 > orb.x
          const [x, y] = [right ? at.x : at.x + size.width, at.y + size.height / 2]
          const start = orb.x + (right ? 66 : -66)
          if (right ? x < start : x > start) return null // over or under the orb: nothing to tie
          const bend = (start + x) / 2
          return (
            <path
              key={s.id}
              pathLength={1}
              className="tether"
              d={`M${start} ${orb.y}C${bend} ${orb.y} ${bend} ${y} ${x} ${y}`}
            />
          )
        })}
      </svg>
      {slots.map((s) => {
        const at = s.at ?? (sizes[s.id] ? spots[loose.indexOf(s)] : null)
        const size = sizes[s.id] ?? { width: 0, height: 0 }
        return (
          <Float
            key={s.id}
            at={at}
            side={at && s.at ? (at.x + size.width / 2 > orb.x ? 1 : -1) : side}
            leaving={leaving.has(s.id)}
            onSize={(found) => setSizes((all) => ({ ...all, [s.id]: found }))}
            onHold={hold}
            onWatch={(is) => (watched.current = is ? s.id : null)}
            onMove={(to) => move(s.id, to)}
            onDrop={(to, speed) => {
              const middle = { x: to.x + size.width / 2, y: to.y + size.height / 2 }
              const { to: end, gone } = glide(middle, speed, screens)
              move(s.id, { x: end.x - size.width / 2, y: end.y - size.height / 2 })
              if (!gone) return
              s.close()
              setTimeout(() => move(s.id, undefined), FOLD_MS)
            }}
            onClose={s.close}
          >
            {s.node}
          </Float>
        )
      })}
      <Dock
        at={orb}
        screen={screen}
        talk={talk}
        her={her}
        controls={controls}
        line={talk.notice ?? (dashboard ? null : (talk.activity ?? doing))}
        helpers={helpers}
        open={open}
        waking={waking}
        onOpen={setOpen}
        onHold={hold}
        onMove={setOrb}
        onDrop={(to) => {
          const at = home(to, screens)
          setOrb(at)
          localStorage.setItem(PLACE_KEY, JSON.stringify(at))
        }}
        onTap={() => conversation.tap()}
        onMode={(mode: Mode) => {
          switchTo(mode)
            .then(() => play(mode === 'active' ? 'listen' : 'dismiss'))
            .catch((err: unknown) => setDoing(errorText(err)))
        }}
      />
    </div>
  )
}

/** What's being said right now, and a little after: the last question and her answer. */
function useCaption(talk: Conversation) {
  const [over, setOver] = useState<number | null>(null) // the last line that has had its time
  const [begun, setBegun] = useState(false)
  const active = talk.orb === 'thinking' || talk.orb === 'speaking'
  if (active && !begun) setBegun(true)

  const from = talk.lines.findLastIndex((l) => l.from === 'you')
  const lines = from < 0 ? [] : talk.lines.slice(from)
  const last = lines.at(-1)
  const answer = lines
    .filter((l) => l.from === 'thea')
    .map((l) => l.text)
    .join('\n')

  useEffect(() => {
    if (active || !begun || !last) return
    const timer = setTimeout(
      () => {
        setOver(last.id)
        setBegun(false)
      },
      staysFor(answer) / 2,
    )
    return () => clearTimeout(timer)
  }, [active, begun, last, answer])

  const visible = begun && last && (active || last.id !== over)
  return {
    lines: visible ? { question: lines[0].text, answer } : null,
    dismiss: () => {
      setOver(last?.id ?? null)
      setBegun(false)
      if (active) void conversation.stopTurn()
    },
  }
}

function Caption({
  question,
  answer,
  activity,
}: {
  question: string
  answer: string
  activity: string | null
}) {
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    end.current?.scrollTo({ top: end.current.scrollHeight })
  }, [answer])
  return (
    <section className="w-92" aria-live="polite">
      <p className="line-clamp-2 text-sm text-muted">{question}</p>
      {answer ? (
        <div ref={end} className="mt-2 max-h-52 overflow-hidden">
          <p className="glow text-lg leading-snug font-light whitespace-pre-wrap">{answer}</p>
        </div>
      ) : (
        <p className="mt-2 text-lg font-light">
          <span className="tool-scan">{activity ?? 'Thinking'}</span>
        </p>
      )}
    </section>
  )
}

function Question({ approval, talk }: { approval: PendingApproval; talk: Conversation }) {
  const [armed, setArmed] = useState(false)
  useEffect(() => {
    const timer = setTimeout(() => setArmed(true), ARM_MS)
    return () => clearTimeout(timer)
  }, [])
  return (
    <ul className="w-96">
      <ApprovalCard
        approval={approval}
        busy={!armed || talk.deciding === approval.approvalId}
        onDecide={(approved) => void conversation.decide(approval, approved)}
      />
    </ul>
  )
}

function Chat({ talk, onClose }: { talk: Conversation; onClose: () => void }) {
  return (
    <section
      aria-label="Chat with THEA"
      className="flex h-120 w-104 flex-col gap-2"
      onPointerDown={() => keys(true)}
      onKeyDown={(e) => e.key === 'Escape' && onClose()}
    >
      <div data-still className="flex min-h-0 flex-1 cursor-auto select-text">
        <Transcript talk={talk} />
      </div>
      <Composer talk={talk} disabled={false} autoFocus />
    </section>
  )
}
