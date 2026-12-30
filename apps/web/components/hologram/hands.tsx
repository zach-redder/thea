'use client'

import type { HandLandmarker } from '@mediapipe/tasks-vision'
import { useEffect, useRef } from 'react'

import {
  closes,
  Ease,
  Firm,
  Grip,
  LONG_MS,
  Pinch,
  reach,
  readHand,
  sameHands,
  Snap,
  snapArea,
  Steady,
  type Area,
  type Hand,
  Stretch,
  Sweep,
  apart,
  type Side,
} from '@/lib/hands'
import { thrown } from '@/lib/flight'
import { type Point, type Screen, type Step } from '@/lib/hologram'
import type { Turned } from '@/components/hologram/model'
import { theaApi } from '@/lib/api-client'
import * as layer from '@/lib/layer'
import { play } from '@/lib/sound'

const TAP_FAR = 24
const FLUNG = 0.0008 // of the width of all screens, per ms: a hand at about 35 cm a second
const FLUNG_MS = 120
const LOST_MS = 300 // a hand the tracker loses for a moment still holds on
const POINT_MS = 200 // how often the app hears where the hand points
const NOBODY_MS = 5_000 // then it looks less often
const AWAY_MS = 3 * 60_000
const LEND_EVERY_MS = 30_000
const FILES = '/hands'
const HELP = [
  ['Quick pinch', 'Click'],
  ['Long pinch', 'Right click'],
  ['Pinch and move', 'Carry, throw, or snap at an edge'],
  ['Both hands', 'Bigger, smaller, take a model apart'],
  ['Pinch on a model', 'Turn it; a fist carries it'],
  ['Quick sweep, flat hand', 'Clear the notes'],
  ['Two fingers up', 'Scroll'],
  ['Pinch both hands, pull apart', 'Workshop'],
]
const AIM_MS = 80 // a hand moves a little while it closes: it meant where it was before
const AHEAD_MS = 40
const TOGETHER_MS = 700 // the second pinch of two never comes at the very same time
const AGAIN_MS = 650 // two clicks this close together are meant for the same place
const AGAIN_PX = 70
const ROLL = 3 // how much farther the page goes than the hand
const COAST_MS = 280

/** What the hands can do with what's hers. `orb` is one of the ids. */
export type Holding = {
  area: (id: string) => Area | null
  put: (id: string, to: Area) => void
  drop: (id: string, at: Area, speed: Point) => void
  tap: (id: string) => void
  /** A flat hand swept over this place, at this speed. */
  sweep: (at: Point, speed: Point) => void
  /** Two pinches pulled apart, or pushed together while the workshop is up. */
  stretch: () => void
  /** The workshop is up. */
  bench: boolean
}

type Seen = {
  hand: Hand | null
  at: Point | null
  /** Where the camera last saw it, and where it's drawn. */
  to: Point
  point: Point
  ms: number
  closed: boolean
  steady: Steady
  ease: Ease | null
  two: Firm
  fist: Firm
  sweep: Sweep
  trail: Step[]
}
type Scroll = { slot: number; at: Point; y: number; box: Element | null; speed: number }
type Held =
  | { kind: 'press'; pinch: Pinch; /** A fist never clicks. */ fist: boolean }
  | {
      kind: 'turn'
      model: HTMLElement
      id: string
      from: Point
      last: Point
      ms: number
      far: number
    }
  | { kind: 'reaching' }
  | { kind: 'stretch'; pull: Stretch }
  | { kind: 'button'; button: HTMLElement }
  | { kind: 'thing' | 'window'; id: string; grip: Grip; path: Step[]; far: number }

function scrolls(under: Element | null): Element | null {
  for (let el = under; el; el = el.parentElement)
    if (el.scrollHeight > el.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(el).overflowY))
      return el
  return null
}

/** What went wrong with the camera, in words he can do something with. */
function problem(err: unknown): string {
  const name = err instanceof DOMException ? err.name : ''
  if (name === 'NotFoundError') return 'I don’t see a camera.'
  if (name === 'NotReadableError') return 'Another program is using the camera.'
  if (name === 'NotAllowedError') return 'Windows doesn’t let me use the camera.'
  return 'I couldn’t start following your hands.'
}

async function tracker(): Promise<HandLandmarker> {
  const { HandLandmarker: Tracker } = await import('@mediapipe/tasks-vision')
  const files = {
    wasmLoaderPath: `${FILES}/vision_wasm_internal.js`,
    wasmBinaryPath: `${FILES}/vision_wasm_internal.wasm`,
  }
  const make = (delegate: 'GPU' | 'CPU') =>
    Tracker.createFromOptions(files, {
      baseOptions: { modelAssetPath: `${FILES}/hand_landmarker.task`, delegate },
      runningMode: 'VIDEO',
      numHands: 2,
      minHandDetectionConfidence: 0.6,
      minHandPresenceConfidence: 0.6,
      minTrackingConfidence: 0.6,
    })
  return make('GPU').catch(() => make('CPU'))
}

/**
 * His hands as a mouse: a quick pinch clicks, a long one right-clicks, pinching and moving carries her things and the
 * PC's windows, two fingers up scroll. The camera is on exactly as long as this is on the page;
 * each picture is looked at here and forgotten.
 */
export function Hands({
  screens,
  holding,
  asking,
  onStop,
}: {
  screens: Screen[]
  holding: Holding
  /** A question of hers is open. */
  asking: boolean
  onStop: (why: string | null) => void
}) {
  const rings = useRef<(HTMLSpanElement | null)[]>([])
  const line = useRef<SVGLineElement>(null)
  const wave = useRef<HTMLSpanElement>(null)
  const target = useRef<HTMLDivElement>(null)
  const latest = useRef({ screens, holding, asking, onStop })
  useEffect(() => {
    latest.current = { screens, holding, asking, onStop }
  })

  useEffect(() => {
    let gone = false
    let stream: MediaStream | null = null
    let finder: HandLandmarker | null = null
    let timer = 0
    // Windows gives a camera to one program: her eyes let go of it while the hands need it (ADR 0035).
    const lend = (on: boolean) => theaApi.lendEyes(on).catch(() => {})
    const lending = setInterval(() => void lend(true), LEND_EVERY_MS)
    const video = document.createElement('video')
    video.muted = true
    video.playsInline = true

    const fresh = (): Seen => ({
      hand: null,
      at: null,
      to: { x: 0, y: 0 },
      point: { x: 0, y: 0 },
      ms: 0,
      closed: true, // it has to be seen open first: a fist that comes into view takes nothing
      steady: new Steady(),
      ease: null,
      two: new Firm(3),
      fist: new Firm(2),
      sweep: new Sweep(),
      trail: [],
    })
    const seen = [fresh(), fresh()]
    let held: Held | null = null
    let taken = 0
    let by: number[] = []
    let last = performance.now()
    let looks = 0
    let told = 0
    let drawing = 0
    let drawn = last
    let scroll: Scroll | null = null
    let clicked: { at: Point; ms: number } | null = null
    const snap = new Snap()
    let edge: { to: Side; screen: Screen } | null = null

    // One place at a time: Windows would work through a queue of old ones long after the hand has stopped.
    let sending = false
    let waiting: Area | null = null
    const carry = (to: Area) => {
      if (sending) return void (waiting = to)
      sending = true
      void layer.carry(to).then(() => {
        sending = false
        const next = waiting
        waiting = null
        if (next) carry(next)
      })
    }

    const turn = (model: HTMLElement, what: Turned['do'], at: Point, by = { x: 0, y: 0 }, ms = 0) =>
      model.dispatchEvent(
        new CustomEvent<Turned>('thea:turn', { detail: { do: what, at, by, ms } }),
      )

    const take = (slot: number, now: number) => {
      const { point, trail } = seen[slot]
      const aim = [...trail].reverse().find(([ms]) => now - ms >= AIM_MS)?.[1] ?? point
      const under = document.elementFromPoint(aim.x, aim.y)
      by = [slot]
      taken = now
      scroll = null
      const button = under?.closest('button')
      const orb = under?.closest('[data-orb]')
      // A yes or a no isn't given by a hand that may just be scratching a nose.
      if (button && !orb && !button.closest('[data-ask]')) {
        held = { kind: 'button', button }
        return
      }
      const model = under?.closest<HTMLElement>('[data-turn]')
      const id = orb ? 'orb' : under?.closest<HTMLElement>('[data-float]')?.dataset.float
      const area = id ? latest.current.holding.area(id) : null
      const fist = seen[slot].fist.on
      const mini = under?.closest('[data-mini]')
      if (model && id && area && !fist && !mini) {
        held = { kind: 'turn', model, id, from: aim, last: point, ms: now, far: 0 }
        turn(model, 'hold', aim)
        return play('tick')
      }
      if (id && area) {
        held = { kind: 'thing', id, grip: new Grip(area, [point]), path: [], far: 0 }
        return play('tick')
      }
      held = { kind: 'press', pinch: new Pinch(aim, now), fist }
    }

    /** The pinch turned out to be a drag: takes hold of the window it started on. */
    const lift = (at: Point) => {
      const reaching: Held = { kind: 'reaching' }
      held = reaching
      void layer.grab(at).then((found) => {
        if (gone || held !== reaching) return
        if (!found) return (held = null)
        const hands = by.map((s) => seen[s].point)
        held = { kind: 'window', id: '', grip: new Grip(found, hands), path: [], far: 0 }
        play('tick')
      })
    }

    const click = (pinch: Pinch, now: number) => {
      const how = pinch.end(now)
      if (!how) return
      const again =
        clicked &&
        now - clicked.ms < AGAIN_MS &&
        Math.hypot(clicked.at.x - pinch.at.x, clicked.at.y - pinch.at.y) < AGAIN_PX
      const at = again && clicked ? clicked.at : pinch.at
      clicked = { at, ms: now }
      layer.tap(at, how, latest.current.asking)
      play('tick')
      wave.current?.animate(
        [0.2, 1].map((size) => ({
          transform: `translate(${at.x}px, ${at.y}px) scale(${size})`,
          opacity: 1.2 - size * 1.2,
        })),
        { duration: 420, easing: 'cubic-bezier(0.2, 0.8, 0.3, 1)' },
      )
    }

    const release = (meant: boolean, now: number, s: Seen) => {
      const at = s.point
      const had = held
      held = null
      if (had?.kind === 'press') {
        if (meant && !had.fist) click(had.pinch, now)
      } else if (had?.kind === 'turn') {
        turn(had.model, meant && had.far < TAP_FAR ? 'tap' : 'release', had.from)
      } else if (had?.kind === 'button') {
        if (meant && had.button.isConnected) had.button.click()
      } else if (had?.kind === 'window') {
        if (!edge || !meant) return
        waiting = null
        layer.snap(at, edge.to)
        play('tick')
      } else if (had?.kind === 'thing') {
        const { area } = had.grip
        const { holding } = latest.current
        if (meant && had.far < TAP_FAR) return holding.tap(had.id)
        // A hand that moves fast is a blur to the camera. Lost in the middle of that, it was throwing.
        const until = meant ? now : s.ms + AHEAD_MS
        const speed = thrown(
          had.path.filter(([ms]) => ms <= until),
          until,
        )
        const fast = Math.hypot(speed.x, speed.y) > flung()
        holding.drop(had.id, area, meant || fast ? speed : { x: 0, y: 0 })
      }
    }

    const flung = () => {
      const { screens } = latest.current
      const left = Math.min(...screens.map((s) => s.left))
      return (Math.max(...screens.map((s) => s.left + s.width)) - left) * FLUNG
    }

    const look = (now: number) => {
      const { landmarks } = finder!.detectForVideo(video, now)
      const found = landmarks
        .slice(0, 2)
        .map((marks) => readHand(marks, video.videoWidth / video.videoHeight))
      const { screens } = latest.current
      const left = Math.min(...screens.map((s) => s.left))
      const top = Math.min(...screens.map((s) => s.top))
      const all = {
        left,
        top,
        width: Math.max(...screens.map((s) => s.left + s.width)) - left,
        height: Math.max(...screens.map((s) => s.top + s.height)) - top,
      }
      const aspect = video.videoWidth / video.videoHeight
      const slots = sameHands(
        seen.map((s) => s.at),
        found.map((f) => f.at),
      )
      found.forEach((hand, i) => {
        const { at, open, two } = hand
        const slot = slots[i]
        const s = seen[slot]
        s.hand = hand
        s.at = at
        s.ms = now
        s.to = s.steady.next(reach(at, all, aspect), now)
        if (!s.ease) {
          s.ease = new Ease(s.to)
          s.point = s.to
        }
        s.trail = [...s.trail.slice(-6), [now, s.point]]
        const fist = s.fist.next(hand.fist)
        const closed = closes(s.closed, open) || fist
        const changed = closed !== s.closed
        s.closed = closed
        const scrolling = s.two.next(two && !closed)
        if (scrolling && !held && scroll?.slot !== slot) {
          const under = document.elementFromPoint(s.point.x, s.point.y)
          const box = under?.closest('[data-float]') ? scrolls(under) : null
          scroll = { slot, at: s.point, y: s.point.y, box, speed: 0 }
        }
        const swept = s.sweep.next(hand.flat && !held, { x: at.x * aspect, y: at.y }, now)
        if (swept) {
          const { x, y } = s.steady.speed
          latest.current.holding.sweep(s.to, { x: x / 1000, y: y / 1000 })
        }
        const ring = rings.current[slot]
        ring?.style.setProperty('--open', String(Math.min(1, Math.max(0, (open - 0.2) / 0.9))))
        ring?.toggleAttribute('data-closed', closed)
        ring?.toggleAttribute('data-two', scrolling)
        if (!changed) return
        if (!closed) letGo(slot, true, now)
        else if (!held) take(slot, now)
        else if (held.kind !== 'button' && by.length === 1) join(slot, now)
      })
      seen.forEach((s, slot) => {
        const { x, y } = s.steady.speed
        const lost = Math.hypot(x, y) > flung() * 1000 ? FLUNG_MS : LOST_MS
        if (s.at && now - s.ms > lost) {
          if (s.closed) letGo(slot, false, now)
          seen[slot] = fresh()
        }
      })
      if (found.length) last = now
      const pointing = seen.find((s) => s.at)
      if (pointing && now - told > POINT_MS) {
        told = now
        layer.point(pointing.point)
      }
    }

    const gap = () => {
      const [a, b] = by.map((slot) => seen[slot].hand)
      return a && b ? apart(a, b, video.videoWidth / video.videoHeight) : Infinity
    }

    /** The other hand pinches too. */
    const join = (slot: number, now: number) => {
      by.push(slot)
      if (held?.kind === 'turn') {
        // With both hands it isn't turned but pulled at.
        const { model, id, from } = held
        turn(model, 'release', from)
        const area = latest.current.holding.area(id)
        const hands = by.map((s) => seen[s].point)
        held = area && { kind: 'thing', id, grip: new Grip(area, hands), path: [], far: TAP_FAR }
        return
      }
      // The first may have moved a little and got hold of the window behind it by now. It wasn't meant.
      const nothing = held?.kind === 'press' || held?.kind === 'reaching' || held?.kind === 'window'
      const pull =
        nothing && now - taken < TOGETHER_MS
          ? Stretch.from(gap(), latest.current.holding.bench)
          : null
      if (!pull) return
      waiting = null
      held = { kind: 'stretch', pull }
    }

    const letGo = (slot: number, meant: boolean, now: number) => {
      if (!by.includes(slot)) return
      by = by.filter((s) => s !== slot)
      if (by.length === 0) release(meant, now, seen[slot])
    }

    const roll = (ms: number) => {
      if (!scroll) return
      const s = seen[scroll.slot]
      const holds = s.at && s.two.on
      const moved = holds ? s.point.y - scroll.y : scroll.speed * ms
      if (holds) {
        scroll.speed += (moved / ms - scroll.speed) * 0.3
        scroll.y = s.point.y
      } else {
        scroll.speed *= Math.exp(-ms / COAST_MS)
        if (Math.abs(scroll.speed) < 0.03) return void (scroll = null)
      }
      const far = moved * ROLL
      if (scroll.box) scroll.box.scrollTop -= far
      else {
        rest += far
        // Not every hair's breadth: the pointer trembles, and each one is a message.
        if (Math.abs(rest) < 6) return
        layer.roll(scroll.at, rest)
        rest = 0
      }
    }
    let rest = 0

    /** As often as the screen is drawn, which is more often than the camera looks. */
    const draw = (now: number) => {
      if (gone) return
      drawing = requestAnimationFrame(draw)
      const ms = Math.min(50, Math.max(1, now - drawn))
      drawn = now
      for (const s of seen) {
        if (!s.at || !s.ease) continue
        const ahead = Math.min(AHEAD_MS, Math.max(0, now - s.ms)) / 1000
        const { x, y } = s.steady.speed
        s.point = s.ease.next({ x: s.to.x + x * ahead, y: s.to.y + y * ahead }, ms)
      }
      roll(ms)
      if (held?.kind === 'press') {
        const { pinch } = held
        const hands = by.map((slot) => seen[slot].point)
        if (hands.length === 2 || pinch.move(hands[0])) lift(pinch.at)
      }
      if (held?.kind === 'turn') {
        const { x, y } = seen[by[0]].point
        const moved = { x: x - held.last.x, y: y - held.last.y }
        held.far += Math.hypot(moved.x, moved.y)
        turn(held.model, 'turn', { x, y }, moved, now - held.ms)
        Object.assign(held, { last: { x, y }, ms: now })
      }
      if (held?.kind === 'stretch' && by.length === 2) {
        if (held.pull.next(gap())) latest.current.holding.stretch()
      }
      if (held && 'grip' in held) {
        const hands = by.map((slot) => seen[slot].point)
        const before = held.grip.area
        const area = held.grip.move(hands)
        const middle = { x: area.left + area.width / 2, y: area.top + area.height / 2 }
        held.far += Math.hypot(area.left - before.left, area.top - before.top)
        held.path = [...held.path.slice(-20), [now, middle]]
        if (held.kind === 'window') carry(area)
        else latest.current.holding.put(held.id, area)
      }
      edge =
        held?.kind === 'window' && by.length === 1
          ? snap.next(seen[by[0]].point, latest.current.screens, now)
          : null
      show(now)
    }

    const show = (now: number) => {
      seen.forEach((s, slot) => {
        const ring = rings.current[slot]
        if (!ring) return
        ring.style.opacity = s.at ? '1' : '0'
        if (s.at) ring.style.transform = `translate(${s.point.x}px, ${s.point.y}px)`
        const long = held?.kind === 'press' && by[0] === slot && now - held.pinch.ms > LONG_MS
        ring.toggleAttribute('data-long', long)
      })
      const box = target.current
      if (box) {
        box.style.opacity = edge ? '1' : '0'
        if (edge) {
          const { left, top, width, height } = snapArea(edge.to, edge.screen)
          Object.assign(box.style, {
            left: `${left + 8}px`,
            top: `${top + 8}px`,
            width: `${width - 16}px`,
            height: `${height - 16}px`,
          })
        }
      }
      const both = held && by.length === 2 ? by.map((slot) => seen[slot].point) : null
      if (!line.current) return
      line.current.style.opacity = both ? '1' : '0'
      if (!both) return
      line.current.setAttribute('x1', String(both[0].x))
      line.current.setAttribute('y1', String(both[0].y))
      line.current.setAttribute('x2', String(both[1].x))
      line.current.setAttribute('y2', String(both[1].y))
    }

    const every = () => {
      if (gone) return
      timer = video.requestVideoFrameCallback(every)
      const now = performance.now()
      if (now - last > AWAY_MS) return latest.current.onStop('Nobody’s waving. Camera’s off.')
      if (now - last > NOBODY_MS && looks++ % 4) return
      look(now)
    }

    const end = () => {
      video.cancelVideoFrameCallback(timer)
      cancelAnimationFrame(drawing)
      stream?.getTracks().forEach((track) => track.stop())
      finder?.close()
      stream = finder = null
      void lend(false)
    }

    void (async () => {
      try {
        await lend(true)
        await layer.hands(true) // before the camera: the app only allows it from here on
        if (gone) return void layer.hands(false)
        const [found, picture] = await Promise.all([
          tracker(),
          navigator.mediaDevices.getUserMedia({
            // As much as it can: a fast hand is a few pictures long, and one farther away a few pixels wide.
            video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 60 } },
          }),
        ])
        finder = found
        stream = picture
        if (gone) return end()
        video.srcObject = stream
        await video.play()
        if (gone) return
        last = performance.now()
        timer = video.requestVideoFrameCallback(every)
        drawing = requestAnimationFrame(draw)
      } catch (err) {
        if (!gone) latest.current.onStop(problem(err))
      }
    })()

    return () => {
      gone = true
      clearInterval(lending)
      void layer.hands(false)
      end()
    }
  }, [])

  const main = screens.find((s) => s.main) ?? screens[0]
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0">
      {main && (
        <dl className="hand-help" style={{ left: main.left + main.width / 2, top: main.top + 56 }}>
          {HELP.map(([how, what]) => (
            <div key={how}>
              <dt>{how}</dt>
              <dd>{what}</dd>
            </div>
          ))}
        </dl>
      )}
      <div ref={target} className="snap-to" />
      <span ref={wave} className="tap-wave" />
      <svg className="absolute inset-0 size-full">
        <line ref={line} className="stretch" />
      </svg>
      {[0, 1].map((slot) => (
        <span
          key={slot}
          ref={(el) => {
            rings.current[slot] = el
          }}
          className="hand-ring"
        >
          <span />
        </span>
      ))}
    </div>
  )
}
