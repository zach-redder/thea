'use client'

import type { HandLandmarker } from '@mediapipe/tasks-vision'
import { useEffect, useRef } from 'react'

import { closes, Grip, reach, readHand, sameHands, Steady, type Area } from '@/lib/hands'
import { speedOf, type Point, type Screen, type Step } from '@/lib/hologram'
import * as layer from '@/lib/layer'
import { play } from '@/lib/sound'

const LOST_MS = 300 // a hand the tracker loses for a moment still holds on
const NOBODY_MS = 5_000 // then it looks less often
const AWAY_MS = 3 * 60_000
const FILES = '/hands'

/** What the hands can do with what's hers. `orb` is one of the ids. */
export type Holding = {
  area: (id: string) => Area | null
  put: (id: string, to: Area) => void
  drop: (id: string, at: Area, speed: Point) => void
  tap: () => void
}

type Seen = { at: Point | null; point: Point; ms: number; closed: boolean; steady: Steady }
type Held =
  | { kind: 'reaching' }
  | { kind: 'button'; button: HTMLElement }
  | { kind: 'thing' | 'window'; id: string; grip: Grip; path: Step[]; far: number }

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
 * Moves her things, and the PC's windows, with his hands. The camera is on exactly as long as this is on the page;
 * each picture is looked at here and forgotten.
 */
export function Hands({
  screens,
  holding,
  onStop,
}: {
  screens: Screen[]
  holding: Holding
  onStop: (why: string | null) => void
}) {
  const rings = useRef<(HTMLSpanElement | null)[]>([])
  const line = useRef<SVGLineElement>(null)
  const latest = useRef({ screens, holding, onStop })
  useEffect(() => {
    latest.current = { screens, holding, onStop }
  })

  useEffect(() => {
    let gone = false
    let stream: MediaStream | null = null
    let finder: HandLandmarker | null = null
    let timer = 0
    const video = document.createElement('video')
    video.muted = true
    video.playsInline = true

    const fresh = (): Seen => ({
      at: null,
      point: { x: 0, y: 0 },
      ms: 0,
      closed: true, // it has to be seen open first: a fist that comes into view takes nothing
      steady: new Steady(),
    })
    const seen = [fresh(), fresh()]
    let held: Held | null = null
    let by: number[] = []
    let last = performance.now()
    let frame = 0

    const take = (slot: number) => {
      const { point } = seen[slot]
      const under = document.elementFromPoint(point.x, point.y)
      by = [slot]
      const button = under?.closest('button')
      const orb = under?.closest('[data-orb]')
      // A yes or a no isn't given by a hand that may just be scratching a nose.
      if (button && !orb && !button.closest('[data-ask]')) {
        held = { kind: 'button', button }
        return
      }
      const id = orb ? 'orb' : under?.closest<HTMLElement>('[data-float]')?.dataset.float
      const area = id ? latest.current.holding.area(id) : null
      if (id && area) {
        held = { kind: 'thing', id, grip: new Grip(area, [point]), path: [], far: 0 }
        return play('tick')
      }
      const reaching: Held = { kind: 'reaching' }
      held = reaching
      void layer.grab(point).then((found) => {
        if (gone || held !== reaching) return
        if (!found) return (held = null)
        const hands = by.map((s) => seen[s].point)
        held = { kind: 'window', id: '', grip: new Grip(found, hands), path: [], far: 0 }
        play('tick')
      })
    }

    const release = (thrown: boolean, now: number) => {
      const had = held
      held = null
      if (had?.kind === 'button') {
        if (thrown && had.button.isConnected) had.button.click()
      } else if (had?.kind === 'thing') {
        const { area } = had.grip
        const middle = { x: area.left + area.width / 2, y: area.top + area.height / 2 }
        const { holding } = latest.current
        if (had.id === 'orb' && thrown && had.far < 24) return holding.tap()
        const still = { x: 0, y: 0 }
        holding.drop(had.id, area, thrown ? speedOf(had.path, [now, middle]) : still)
      }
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
      const slots = sameHands(
        seen.map((s) => s.at),
        found.map((f) => f.at),
      )
      found.forEach(({ at, open }, i) => {
        const slot = slots[i]
        const s = seen[slot]
        s.at = at
        s.ms = now
        s.point = s.steady.next(reach(at, all), now)
        const closed = closes(s.closed, open)
        const changed = closed !== s.closed
        s.closed = closed
        const ring = rings.current[slot]
        ring?.style.setProperty('--open', String(Math.min(1, Math.max(0, (open - 0.2) / 0.9))))
        ring?.toggleAttribute('data-closed', closed)
        if (!changed) return
        if (!closed) letGo(slot, true, now)
        else if (!held) take(slot)
        else if (held.kind !== 'button' && by.length === 1) by.push(slot)
      })
      seen.forEach((s, slot) => {
        if (s.at && now - s.ms > LOST_MS) {
          if (s.closed) letGo(slot, false, now)
          seen[slot] = fresh()
        }
      })
      if (found.length) last = now

      if (held && 'grip' in held) {
        const hands = by.map((slot) => seen[slot].point)
        const before = held.grip.area
        const area = held.grip.move(hands)
        const middle = { x: area.left + area.width / 2, y: area.top + area.height / 2 }
        held.far += Math.hypot(area.left - before.left, area.top - before.top)
        held.path = [...held.path.slice(-12), [now, middle]]
        if (held.kind === 'window') layer.carry(area)
        else latest.current.holding.put(held.id, area)
      }
      draw()
    }

    const letGo = (slot: number, thrown: boolean, now: number) => {
      if (!by.includes(slot)) return
      by = by.filter((s) => s !== slot)
      if (by.length === 0) release(thrown, now)
    }

    const draw = () => {
      seen.forEach((s, slot) => {
        const ring = rings.current[slot]
        if (!ring) return
        ring.style.opacity = s.at ? '1' : '0'
        if (s.at) ring.style.transform = `translate(${s.point.x}px, ${s.point.y}px)`
      })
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
      if (now - last > NOBODY_MS && frame++ % 4) return
      look(now)
    }

    const end = () => {
      video.cancelVideoFrameCallback(timer)
      stream?.getTracks().forEach((track) => track.stop())
      finder?.close()
      stream = finder = null
    }

    void (async () => {
      try {
        await layer.hands(true) // before the camera: the app only allows it from here on
        if (gone) return void layer.hands(false)
        const [found, picture] = await Promise.all([
          tracker(),
          navigator.mediaDevices.getUserMedia({
            video: { width: 640, height: 480, frameRate: 30 },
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
      } catch (err) {
        if (!gone) latest.current.onStop(problem(err))
      }
    })()

    return () => {
      gone = true
      void layer.hands(false)
      end()
    }
  }, [])

  return (
    <div aria-hidden className="pointer-events-none absolute inset-0">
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
