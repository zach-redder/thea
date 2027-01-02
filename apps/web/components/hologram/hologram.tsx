'use client'

import { type CSSProperties, memo, useCallback, useEffect, useRef, useState } from 'react'

import { ApprovalCard } from '@/components/approval-card'
import { Composer } from '@/components/composer'
import { Dock, type Control } from '@/components/hologram/dock'
import { Effects } from '@/components/hologram/effects'
import { Float } from '@/components/hologram/float'
import { Hands, type Holding } from '@/components/hologram/hands'
import { Instrument } from '@/components/hologram/instruments'
import { Wheel, type Option } from '@/components/hologram/wheel'
import { WorkshopPanel } from '@/components/hologram/workshop'
import { Transcript } from '@/components/transcript'
import { theaApi, type Mode, type PendingApproval } from '@/lib/api-client'
import { conversation, useConversation, type Conversation } from '@/lib/conversation'
import { needsName, resting } from '@/lib/ears'
import { herState, lookAgain } from '@/lib/her-state'
import { useFlights, type Body } from '@/components/hologram/use-flights'
import {
  add,
  arrange,
  bench as benchAfter,
  expire,
  FOLLOW_MS,
  LARGEST,
  MINI,
  fromLive,
  fromNote,
  home,
  regrown,
  screenAt,
  settled,
  show,
  spread,
  staysFor,
  sweepable,
  roomySide,
  type Item,
  type Point,
  type Screen,
  type Size,
  type WorkshopView,
} from '@/lib/hologram'
import {
  hide,
  inHologram,
  keys,
  on,
  openDashboard,
  ready,
  solid,
  tune,
  type Act,
  type Turn,
} from '@/lib/layer'
import { news } from '@/lib/jobs'
import { play } from '@/lib/sound'
import { useApiToken } from '@/lib/use-api-token'
import { useEyes } from '@/lib/use-eyes'
import { useJobs } from '@/lib/use-jobs'
import { errorText, useLoaded } from '@/lib/use-loaded'
import { useNow } from '@/lib/use-now'
import { sessionTime } from '@/lib/tasks'
import { formatTime } from '@/lib/dates'
import { useHerState } from '@/lib/use-her-state'
import { aimed, wheelAt } from '@/lib/wheel'

const PLACE_KEY = 'thea.hologram_place'
const WOKEN_KEY = 'thea.hologram_woken'
const TOUCH_EVERY_MS = 120
const TICK_MS = 400
const SWEPT_MS = 130 // how far back a sweep reaches
const SWEPT_PX = 70
const SWEPT_ON = 3
const FOLD_MS = 340
const SHOCK_MS = 1_900
const LINE_MS = 4_500
const WAKE_MS = 1_700
const BACK_MS = 1_100
const WHEEL_FOLD_MS = 260
const FLY_MS = 420
const MINUTE_MS = 60_000
const PROTOCOL_EVERY_MS = MINUTE_MS
const NEEDS_EVERY_MS = 10_000
const TOLD_MS = 8_000
const LOOK = 'Take a look at my screen. What stands out?'
const WHAT = 'What’s this, where I’m pointing?'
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
  const [shown, setShown] = useState(true) // the app hides it while he's in the dashboard or a game
  const [scales, setScales] = useState<Record<string, number>>({})
  const [byHand, setByHand] = useState(false)
  const [front, setFront] = useState<string | null>(null) // what was touched last lies on top
  const [carried, setCarried] = useState<string | null>(null)
  const [dragged, setDragged] = useState<string | null>(null)
  const [wheel, setWheel] = useState<{ press: Point; at: Point } | null>(null)
  const [aim, setAim] = useState<number | null>(null)
  const [picked, setPicked] = useState<number | null>() // undefined: still open
  const [flying, setFlying] = useState(false)
  const [doing, setDoing] = useState<string | null>(null)
  const [bench, setBench] = useState<WorkshopView | null>(null)
  const jobs = useJobs()
  const now = useNow(MINUTE_MS / 2)
  const { data: day, reload: reloadDay } = useLoaded(theaApi.today)
  const { data: focus, reload: reloadFocus } = useLoaded(theaApi.focus)
  const eyes = useEyes()
  const [protocol, setProtocol] = useState<string | null>(null)
  const [needs, setNeeds] = useState<string | null>(null)
  const [told, setTold] = useState(false)
  const [shock, setShock] = useState<{ id: number; name: string | null } | null>(null)
  const held = useRef(false)
  const watched = useRef<string | null>(null)
  const said = useCaption(talk)
  const busyWaking = useRef<ReturnType<typeof setTimeout>>(undefined)

  const put = useCallback((next: Item | null) => {
    if (next) setItems((all) => add(all, next, Date.now()))
  }, [])
  const unfold = useCallback(
    (...what: Parameters<typeof show>[0][]) => {
      play('open')
      what.forEach((shape) => put(show(shape, Date.now())))
    },
    [put],
  )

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

  const latestJobs = useRef(jobs)
  useEffect(() => {
    latestJobs.current = jobs
  }, [jobs])
  const latest = useRef(items)
  useEffect(() => {
    latest.current = items
  }, [items])

  // What there is to show.
  useEffect(() => {
    let quiet: ReturnType<typeof setTimeout> | undefined
    const stops = [
      conversation.overhear((event) => {
        if (event.type === 'jobs') {
          const ids = news(latestJobs.current, event.jobs)
          if (ids.length) play('open')
          ids.forEach((id) => put(show({ kind: 'job', id }, Date.now())))
        }
        // The job's own panel shows it.
        if (
          event.type === 'remark' &&
          latestJobs.current.some((j) => j.report === event.text && !j.told)
        )
          return
        if (event.type === 'show' && event.view.kind === 'workshop') {
          const { view } = event
          if (!view.more) {
            play(view.closed ? 'close' : 'triumph')
            setPlaces((all) =>
              Object.fromEntries(Object.entries(all).filter(([id]) => !id.startsWith('bench-'))),
            )
          }
          return setBench((now) => benchAfter(now, view))
        }
        if (event.type === 'offer_over')
          return fold(latest.current.filter((i) => i.shape.kind === 'offer').map((i) => i.id))
        if (event.type === 'protocol') {
          if (!event.once) setProtocol(event.name)
          setShock((last) => ({ id: (last?.id ?? 0) + 1, name: event.name }))
          play(event.name ? 'triumph' : 'close')
          // The room is cleared for it. What Zach put somewhere, or has to see, stays.
          if (event.name)
            fold(
              latest.current
                .filter((i) => !i.at && i.shape.kind !== 'alert' && i.shape.kind !== 'reminder')
                .map((i) => i.id),
            )
        }
        const next = fromLive(event, Date.now())
        if (next?.shape.kind === 'saved') play('confirm')
        else if (event.type === 'show') play('open')
        else if (next?.shape.kind === 'offer') play('attention')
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
      on<boolean>('shown', (now) => {
        setShown(now)
        clearTimeout(busyWaking.current)
        setWaking(now)
        if (now) busyWaking.current = setTimeout(() => setWaking(false), BACK_MS)
        else setWheel(null)
      }),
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
  }, [put, fold])

  // A call began, or she has forgotten his voice: that has to be seen, or she just seems deaf.
  useEffect(() => {
    const look = () =>
      theaApi
        .listening()
        .then((room) => setNeeds(needsName(room)))
        .catch(() => {})
    void look()
    const timer = setInterval(() => void look(), NEEDS_EVERY_MS)
    return () => clearInterval(timer)
  }, [])
  useEffect(() => {
    if (!needs) return
    const begin = setTimeout(() => setTold(true))
    const end = setTimeout(() => setTold(false), TOLD_MS)
    return () => {
      clearTimeout(begin)
      clearTimeout(end)
    }
  }, [needs])

  // One may have been on before this opened. It also ends by itself, after half a day.
  useEffect(() => {
    const look = () =>
      theaApi
        .protocols()
        .then((found) => setProtocol(found.active))
        .catch(() => {}) // not paired, or she's down; the orb says so already
    void look()
    const timer = setInterval(() => void look(), PROTOCOL_EVERY_MS)
    return () => clearInterval(timer)
  }, [])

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

  // The keys and the wheel come from the app; what they do is decided further down, with everything in reach.
  const run = useRef<(action: string) => void>(() => {})
  const turn = useRef<(to: Turn) => void>(() => {})
  useEffect(() => {
    const stops = [
      on<string>('do', (action) => run.current(action)),
      on<Turn>('wheel', (to) => turn.current(to)),
    ]
    return () => stops.forEach((stop) => stop())
  }, [])
  const wire = useCallback((acts: typeof run.current, turns: typeof turn.current) => {
    run.current = acts
    turn.current = turns
  }, [])

  // Filled in further down, once everything has its place.
  const world = useRef<{
    bodies: Body[]
    move: (id: string, to: Point) => void
    close: (id: string) => void
  }>({
    bodies: [],
    move: () => {},
    close: () => {},
  })
  const knows = useCallback((found: typeof world.current) => {
    world.current = found
  }, [])
  const {
    flying: thrown,
    start,
    stop,
  } = useFlights({
    bodies: () => world.current.bodies,
    screens: screens ?? [],
    onMove: (id, to) => world.current.move(id, to),
    onGone: (id) => world.current.close(id),
  })

  // She goes with the mouse at once. The windows around her come after in bigger steps; they glide in between.
  const dock = useRef<HTMLDivElement>(null)
  const heading = useRef<Point>(null)
  const follow = useRef<ReturnType<typeof setTimeout>>(undefined)
  const [travels, setTravels] = useState(false)
  const moveOrb = useCallback((to: Point) => {
    if (dock.current) dock.current.style.transform = `translate(${to.x}px, ${to.y}px)`
    if (!heading.current) setTravels(true)
    heading.current = to
    follow.current ??= setTimeout(() => {
      follow.current = undefined
      if (heading.current) setOrb(heading.current)
    }, FOLLOW_MS)
  }, [])
  const landOrb = useCallback((at: Point) => {
    clearTimeout(follow.current)
    follow.current = undefined
    heading.current = null
    // Also here: if she ends where the last step left her, React sees nothing to change.
    if (dock.current) dock.current.style.transform = `translate(${at.x}px, ${at.y}px)`
    setTravels(false)
    setOrb(at)
  }, [])
  useEffect(() => () => clearTimeout(follow.current), [])

  const closeChat = useCallback(() => {
    setChat(false)
    keys(false)
  }, [])
  const pull = useCallback(
    (title: string, text: string) =>
      put(fromNote({ title, body: text, tag: 'pulled' }, Date.now())),
    [put],
  )

  if (!screens) return <div data-layer className="fixed inset-0" />

  const screen = screenAt(orb, screens)
  const side = roomySide(orb, screen)
  const her = herState(signals)
  const working = talk.orb === 'thinking' || talk.orb === 'speaking'

  const mode = (to: Mode) => {
    switchTo(to)
      .then(() => play(to === 'active' ? 'listen' : 'dismiss'))
      .catch((err: unknown) => setDoing(errorText(err)))
  }
  const say = (text: string) => {
    setDoing(text)
    setTimeout(() => setDoing((now) => (now === text ? null : now)), LINE_MS)
  }
  const mute = async () => {
    try {
      // Asked again: it may have been switched somewhere else a moment ago.
      const ears = !(await theaApi.listening()).on
      await theaApi.setListening(ears)
      conversation.know({ ears })
      play(ears ? 'listen' : 'dismiss')
      say(ears ? 'I’m listening' : 'Microphone off')
    } catch (err) {
      say(errorText(err))
    }
    lookAgain()
  }
  const shut = () => {
    play('close')
    setBench(null)
  }
  const asleep = resting(talk.her)
  const session = focus?.session ?? null
  const focusing = session && now && sessionTime(session, now)
  const acts: Record<string, () => void> = {
    talk: () => conversation.tap(),
    stop: () => {
      setDoing(null)
      if (conversation.handsFree()) conversation.endVoice()
      else void conversation.stopTurn()
    },
    mute: () => void mute(),
    type: () => {
      if (chat) return closeChat()
      play('open')
      setChat(true)
      keys(true)
    },
    look: () => conversation.sendTyped(LOOK),
    what: () => conversation.sendTyped(WHAT),
    day: () => unfold({ kind: 'instrument', name: 'day' }),
    pc: () => unfold({ kind: 'instrument', name: 'pc' }),
    tasks: () => unfold({ kind: 'instrument', name: 'tasks' }),
    focus: () => unfold({ kind: 'instrument', name: 'focus' }),
    protocols: () => unfold({ kind: 'protocols' }),
    normal: () => {
      theaApi
        .runProtocol(null)
        .then((done) => say(done.said))
        .catch((err: unknown) => say(errorText(err)))
    },
    workshop: () => {
      if (bench) return shut()
      theaApi.openWorkshop(null).catch((err: unknown) => say(errorText(err)))
    },
    jobs: () => unfold(...jobs.slice(-3).map((j) => ({ kind: 'job' as const, id: j.id }))),
    clear: () => {
      play('close')
      setBench(null)
      closeChat()
      said.fold()
      setPlaces({})
      fold(items.map((i) => i.id))
    },
    sleep: () => mode(asleep ? 'active' : 'asleep'),
    hands: () => {
      play(byHand ? 'dismiss' : 'open')
      say(byHand ? 'Camera off' : 'Pinch to hold something')
      setByHand(!byHand)
    },
    dashboard: openDashboard,
  }
  // Every option keeps its direction, like the hours of a clock, so a hand learns where they are.
  const next = day?.agenda.items.find((i) => !i.allDay && Date.parse(i.end) > (now?.getTime() ?? 0))
  const left = day?.tasks.length ?? 0
  const options: Option[] = [
    working
      ? { icon: 'stop', label: 'Stop', run: acts.stop }
      : { icon: 'talk', label: asleep ? 'Wake her and talk' : 'Talk', run: acts.talk },
    { icon: 'eye', label: 'Look at my screen', run: acts.look },
    {
      icon: 'today',
      label: 'Your day',
      hint: next && `${formatTime(next.start)} ${next.title}`,
      run: acts.day,
    },
    {
      icon: 'tasks',
      label: 'Tasks',
      count: left,
      hint: day ? (left ? `${left} left for today` : 'Nothing left for today') : undefined,
      run: acts.tasks,
    },
    {
      icon: 'focus',
      label: session ? (session.hardcore ? 'Locked in' : 'In focus') : 'Focus',
      hint: focusing ?? 'Pick a task and begin',
      lit: session !== null,
      run: acts.focus,
    },
    protocol
      ? { icon: 'protocol', label: `End ${protocol}`, lit: true, run: acts.normal }
      : { icon: 'protocol', label: 'Protocols', run: acts.protocols },
    { icon: 'clear', label: 'Clear the screen', run: acts.clear },
    {
      icon: 'workshop',
      label: bench ? 'Put the workshop away' : 'Workshop',
      lit: bench !== null,
      run: acts.workshop,
    },
    {
      icon: 'hand',
      label: byHand ? 'Stop using hands' : 'Use my hands',
      lit: byHand,
      run: acts.hands,
    },
    { icon: 'open', label: 'Dashboard', run: acts.dashboard },
    { icon: 'type', label: chat ? 'Close the chat' : 'Type', lit: chat, run: acts.type },
    {
      icon: talk.ears ? 'mic' : 'micOff',
      label: talk.ears ? 'Mute the microphone' : 'Microphone on',
      run: acts.mute,
    },
  ]
  const turned = (to: Turn) => {
    if (to.do === 'open') {
      play('open')
      setOpen(false)
      setAim(null)
      setPicked(undefined)
      setFlying(true)
      reloadDay()
      reloadFocus()
      return setWheel({ press: to, at: wheelAt(to, screenAt(to, screens)) })
    }
    if (!wheel || picked !== undefined) return
    const now = aimed(wheel.press, to, options.length)
    if (to.do === 'point') {
      if (now !== aim) {
        setAim(now)
        if (now !== null) play('tick')
      }
      return
    }
    setPicked(now)
    if (now === null) play('close')
    else options[now].run()
    setTimeout(() => setWheel(null), WHEEL_FOLD_MS)
    setTimeout(() => setFlying(false), WHEEL_FOLD_MS + FLY_MS)
  }
  const controls: Control[] = [
    ...(working
      ? [{ icon: 'stop', label: 'Stop', press: () => void conversation.stopTurn() } as const]
      : []),
    {
      icon: talk.ears ? 'mic' : 'micOff',
      label: talk.ears ? 'Mute the microphone' : 'Turn the microphone on',
      lit: talk.ears,
      press: acts.mute,
    },
    {
      icon: 'type',
      label: chat ? 'Close the chat' : 'Type to her',
      lit: chat,
      press: acts.type,
    },
    {
      icon: 'today',
      label: 'Your day',
      press: acts.day,
    },
    {
      icon: 'health',
      label: 'This computer',
      press: acts.pc,
    },
    {
      icon: 'hand',
      label: byHand ? 'Stop using your hands' : 'Move things with your hands',
      lit: byHand,
      press: acts.hands,
    },
    ...(jobs.length
      ? [{ icon: 'jobs', label: 'What she’s working on', press: acts.jobs } as const]
      : []),
    { icon: 'open', label: 'Open the dashboard', press: openDashboard },
    { icon: 'hide', label: 'Hide. The tray icon brings her back', press: hide },
  ]

  type Slot = {
    id: string
    at?: Point
    bench?: boolean
    node: React.ReactNode
    close: () => void
  }
  const own = (id: string, node: React.ReactNode, close: () => void): Slot => ({
    id,
    at: places[id],
    node,
    close,
  })
  const benched: Slot[] = (bench?.panels ?? []).map((panel) => ({
    ...own(`bench-${bench?.topic}-${panel.id}`, <Panel panel={panel} onPull={pull} />, () => {
      play('close')
      setBench((now) => now && { ...now, panels: now.panels.filter((p) => p.id !== panel.id) })
    }),
    bench: true,
  }))
  const slots: Slot[] = [
    ...benched,
    ...(chat ? [own('chat', <Chat talk={talk} onClose={closeChat} />, closeChat)] : []),
    ...(chat
      ? []
      : talk.approvals.map((a) =>
          own(
            `ask-${a.approvalId}`,
            <Question approval={a} talk={talk} />,
            () => void conversation.decide(a, false),
          ),
        )),
    ...(said.lines && !chat
      ? [own('caption', <Caption {...said.lines} activity={talk.activity} />, said.dismiss)]
      : []),
    ...items.map((i) => ({
      id: i.id,
      at: i.at,
      node: <Shown id={i.id} shape={i.shape} scale={scales[i.id] ?? 1} onFold={fold} />,
      close: () => {
        play('close')
        fold([i.id])
      },
    })),
  ]
  const benchSpots = spread(
    // As big as it was at first: making one larger doesn't push the others around.
    benched.map((s) => {
      const [size, scale] = [sizes[s.id] ?? { width: 384, height: 220 }, scales[s.id] ?? 1]
      return { width: size.width / scale, height: size.height / scale }
    }),
    screens,
    orb,
  )
  const loose = slots.filter((s) => !s.at && !s.bench)
  const spots = arrange(
    loose.map((s) => sizes[s.id] ?? { width: 320, height: 160 }),
    orb,
    screen,
  )
  const sizeOf = (id: string) => sizes[id] ?? { width: 0, height: 0 }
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

  const spotOf = (s: Slot) => (s.bench ? benchSpots[benched.indexOf(s)] : spots[loose.indexOf(s)])
  const placeOf = (s: Slot): Point | null => s.at ?? (sizes[s.id] ? spotOf(s) : null)
  const scaleTo = (id: string, scale: number) => setScales((all) => ({ ...all, [id]: scale }))
  const resize = (s: Slot, scale: number) => {
    const [at, was, by] = [placeOf(s), sizeOf(s.id), scale / (scales[s.id] ?? 1)]
    scaleTo(s.id, scale)
    // What has no place of its own gets one beside the orb, whatever its size.
    if (!at || !(s.at || s.bench)) return
    const will = { width: was.width * by, height: was.height * by }
    // In one go: measured only after it's drawn, a second notch would count from the old size.
    setSizes((all) => ({ ...all, [s.id]: will }))
    move(s.id, regrown(at, was, will, screens))
  }
  const drop = (id: string, to: Point, speed: Point) => {
    if (scales[id]) scaleTo(id, settled(scales[id]))
    start(id, to, speed, sizeOf(id))
  }
  const dropOrb = (to: Point) => {
    const at = home(to, screens)
    landOrb(at)
    localStorage.setItem(PLACE_KEY, JSON.stringify(at))
  }
  const holding: Holding = {
    area: (id) => {
      if (id === 'orb') return { left: orb.x - 50, top: orb.y - 50, width: 100, height: 100 }
      const s = slots.find((found) => found.id === id)
      const at = s && placeOf(s)
      return at ? { left: at.x, top: at.y, ...sizes[id] } : null
    },
    put: (id, to) => {
      stop(id)
      setCarried(id)
      setFront(id)
      const middle = { x: to.left + to.width / 2, y: to.top + to.height / 2 }
      if (id === 'orb') return moveOrb(middle)
      const size = sizes[id]
      if (!size) return
      const before = scales[id] ?? 1
      const [width, height] = [size.width / before, size.height / before]
      const scale = Math.min(LARGEST, Math.max(MINI, to.width / width))
      scaleTo(id, scale)
      move(id, { x: middle.x - (width * scale) / 2, y: middle.y - (height * scale) / 2 })
    },
    drop: (id, at, speed) => {
      setCarried(null)
      if (id === 'orb') return dropOrb({ x: at.left + at.width / 2, y: at.top + at.height / 2 })
      drop(id, { x: at.left, y: at.top }, speed)
    },
    tap: (id) => {
      setCarried(null)
      if (id === 'orb') conversation.tap()
      else if ((scales[id] ?? 1) < 0.5) {
        const s = slots.find((found) => found.id === id)
        if (s) resize(s, 1)
      }
    },
    sweep: (at, speed) => {
      const from = { x: at.x - speed.x * SWEPT_MS, y: at.y - speed.y * SWEPT_MS }
      const [left, right] = [Math.min(from.x, at.x) - SWEPT_PX, Math.max(from.x, at.x) + SWEPT_PX]
      const [top, bottom] = [Math.min(from.y, at.y) - SWEPT_PX, Math.max(from.y, at.y) + SWEPT_PX]
      const swept = items.filter((i) => {
        const place = spots[loose.findIndex((s) => s.id === i.id)]
        const { width, height } = sizeOf(i.id)
        return (
          place &&
          sweepable(i) &&
          place.x < right &&
          place.x + width > left &&
          place.y < bottom &&
          place.y + height > top
        )
      })
      if (swept.length) play('close')
      const push = { x: speed.x * SWEPT_ON, y: speed.y * SWEPT_ON }
      swept.forEach((i) =>
        start(i.id, spots[loose.findIndex((s) => s.id === i.id)], push, sizeOf(i.id)),
      )
    },
    stretch: () => acts.workshop(),
    bench: bench !== null,
  }
  const main = screens.find((s) => s.main) ?? screens[0]
  const around = {
    bodies: slots.flatMap((s): Body[] => {
      const at = placeOf(s)
      const loose = Boolean(s.at || s.bench) && carried !== s.id && !leaving.has(s.id)
      return at ? [{ id: s.id, at, size: sizeOf(s.id), loose }] : []
    }),
    move,
    close: (id: string) => {
      slots.find((s) => s.id === id)?.close()
      setTimeout(() => move(id, undefined), FOLD_MS)
    },
  }

  return (
    <div
      data-layer
      data-away={!shown || undefined}
      className="fixed inset-0 overflow-hidden text-text"
    >
      <Wired run={(action) => acts[action]?.()} turn={turned} wire={wire} />
      <Known what={around} tell={knows} />
      <Effects />
      {shock && <Shock key={shock.id} from={orb} name={shock.name} onDone={() => setShock(null)} />}
      {bench && (
        <>
          <div aria-hidden className="bench-floor" />
          <header
            key={bench.topic}
            data-solid
            className="bench-title"
            style={{ left: main.left + main.width / 2, top: main.top + 36 }}
          >
            <h1 className="glow text-4xl font-extralight tracking-tight">{bench.title}</h1>
            <nav className="flex gap-2">
              {bench.topic && (
                <button
                  type="button"
                  onClick={() =>
                    void theaApi.openWorkshop(null).catch((err) => say(errorText(err)))
                  }
                >
                  Something else
                </button>
              )}
              <button type="button" onClick={shut}>
                Put away
              </button>
            </nav>
          </header>
        </>
      )}
      <svg className="pointer-events-none absolute inset-0 size-full" aria-hidden>
        {slots.map((s) => {
          if (s.bench) return null
          const at = s.at ?? spots[loose.indexOf(s)]
          const size = sizes[s.id]
          if (!size || leaving.has(s.id) || wheel || travels || dragged === s.id) return null
          const right = at.x + size.width / 2 > orb.x
          const [x, y] = [right ? at.x : at.x + size.width, at.y + size.height / 2]
          const start = orb.x + (right ? 66 : -66)
          if (right ? x < start : x > start) return null // over or under the orb: nothing to tie
          const bend = (start + x) / 2
          const d = `M${start} ${orb.y}C${bend} ${orb.y} ${bend} ${y} ${x} ${y}`
          return (
            <g key={s.id}>
              <path pathLength={1} className="tether" d={d} />
              <path pathLength={1} className="spark" d={d} />
            </g>
          )
        })}
      </svg>
      {slots.map((s) => {
        const at = placeOf(s)
        const size = sizes[s.id] ?? { width: 0, height: 0 }
        return (
          <Float
            key={s.id}
            id={s.id}
            at={at}
            scale={scales[s.id] ?? 1}
            carried={carried === s.id}
            flying={thrown.has(s.id)}
            onScale={(scale) => resize(s, scale)}
            side={at && s.at ? (at.x + size.width / 2 > orb.x ? 1 : -1) : side}
            leaving={leaving.has(s.id)}
            onSize={(found) => setSizes((all) => ({ ...all, [s.id]: found }))}
            layer={s.id.startsWith('ask-') ? 2 : front === s.id ? 1 : 0}
            onHold={(on) => {
              hold(on)
              setDragged(on ? s.id : null)
              if (!on) return
              stop(s.id)
              setFront(s.id)
            }}
            onWatch={(is) => (watched.current = is ? s.id : null)}
            onMove={(to) => move(s.id, to)}
            onDrop={(to, speed) => drop(s.id, to, speed)}
            onClose={s.close}
          >
            {s.node}
          </Float>
        )
      })}
      {wheel && <Wheel at={wheel.at} options={options} aim={aim} picked={picked} />}
      <Dock
        box={dock}
        at={wheel && picked === undefined ? wheel.at : orb}
        away={wheel ? 'there' : flying ? 'moving' : null}
        camera={byHand}
        eyes={eyes.watching}
        screen={screen}
        talk={talk}
        her={her}
        controls={controls}
        line={talk.notice ?? talk.activity ?? doing}
        jobs={jobs.filter((j) => j.state === 'running')}
        asking={
          talk.approvals.length > 0 || items.some((i) => i.shape.kind === 'alert' && i.shape.urgent)
        }
        protocol={protocol}
        focus={focusing && `${session.hardcore ? 'Locked in' : 'In focus'}, ${focusing}`}
        needs={needs}
        told={told && !resting(talk.her)}
        open={open && !wheel}
        waking={waking}
        onOpen={setOpen}
        onHold={hold}
        onMove={moveOrb}
        onDrop={dropOrb}
        onTap={acts.talk}
        onMode={mode}
        onTune={tune}
      />
      {byHand && shown && (
        <Hands
          screens={screens}
          holding={holding}
          asking={talk.approvals.length > 0}
          onStop={(why) => {
            setByHand(false)
            setCarried(null)
            if (why) say(why)
          }}
        />
      )}
    </div>
  )
}

/** A protocol begins: light runs out from her over every screen. When it ends, it comes back in. */
function Shock({ from, name, onDone }: { from: Point; name: string | null; onDone: () => void }) {
  const done = useRef(onDone)
  useEffect(() => {
    done.current = onDone
  })
  useEffect(() => {
    const timer = setTimeout(() => done.current(), SHOCK_MS)
    return () => clearTimeout(timer)
  }, [])
  const reach = Math.hypot(
    Math.max(from.x, window.innerWidth - from.x),
    Math.max(from.y, window.innerHeight - from.y),
  )
  return (
    <div
      aria-hidden
      className="shock"
      data-ending={name === null || undefined}
      style={{ left: from.x, top: from.y, '--reach': reach / 280 } as CSSProperties}
    >
      <span />
      <span />
      <span />
    </div>
  )
}

// While something is dragged everything gets a new place with every step of the mouse. What's in the windows stays
// the same, so it isn't worked out again.
const Panel = memo(WorkshopPanel)
const Shown = memo(function Shown({
  id,
  shape,
  scale,
  onFold,
}: {
  id: string
  shape: Item['shape']
  scale: number
  onFold: (ids: string[]) => void
}) {
  return <Instrument shape={shape} scale={scale} onDone={() => onFold([id])} />
})

/** Tells what's in the air where everything is right now. */
function Known<T>({ what, tell }: { what: T; tell: (what: T) => void }) {
  useEffect(() => tell(what))
  return null
}

/** Hands the app's events what they do right now. */
function Wired({
  run,
  turn,
  wire,
}: {
  run: (action: string) => void
  turn: (to: Turn) => void
  wire: (run: (action: string) => void, turn: (to: Turn) => void) => void
}) {
  useEffect(() => wire(run, turn))
  return null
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
    /** Out of sight, while she goes on. */
    fold: () => {
      setOver(last?.id ?? null)
      if (!active) setBegun(false)
    },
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
    <ul className="w-96" data-ask>
      <ApprovalCard
        approval={approval}
        busy={!armed || talk.deciding === approval.approvalId}
        onDecide={(approved) => void conversation.decide(approval, approved)}
      />
    </ul>
  )
}

const Chat = memo(function Chat({ talk, onClose }: { talk: Conversation; onClose: () => void }) {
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
})
