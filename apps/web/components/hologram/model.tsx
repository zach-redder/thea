'use client'

import { useEffect, useMemo, useRef, useState } from 'react'

import { theaApi } from '@/lib/api-client'
import type { Point } from '@/lib/hologram'
import { build, moved, opening, pick, project, Turntable, type Look, type Part } from '@/lib/model'
import { play } from '@/lib/sound'
import { useLoaded } from '@/lib/use-loaded'

const SIZE = 400
const MOST_NAMES = 14
const HOT = 0.9
const FORMS_MS = 900 // its parts come together out of the air
const TAP_PX = 6
const PC_EVERY_MS = 5_000

/** What a hand in front of the camera does to a model (hands.tsx sends it). */
export type Turned = { do: 'hold' | 'turn' | 'release' | 'tap'; at: Point; by: Point; ms: number }

/** A model in the air: pinch or drag to turn it, make it bigger to take it apart, tap a part to hear what it is. */
export function Model({ title, parts, scale }: { title: string; parts: Part[]; scale: number }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [table] = useState(() => new Turntable())
  const model = useMemo(() => build(parts), [parts])
  const [chosen, setChosen] = useState<number | null>(null)
  const look = useRef<Look>({ yaw: 0, pitch: 0, open: 1, size: SIZE })
  const latest = useRef({ model, parts, scale, chosen })
  useEffect(() => {
    latest.current = { model, parts, scale, chosen }
  })

  /** Where on the drawing something on the screen is, however big it is right now. */
  const inside = (at: Point): Point => {
    const { left, top, width } = canvas.current!.getBoundingClientRect()
    return { x: ((at.x - left) / width) * SIZE, y: ((at.y - top) / width) * SIZE }
  }
  const choose = (at: Point) => {
    const found = pick(latest.current.model, inside(at), look.current)
    if (found === latest.current.chosen) return setChosen(null)
    if (found !== null) play('tick')
    setChosen(found)
  }
  const act = useRef(choose)
  useEffect(() => {
    act.current = choose
  })

  useEffect(() => {
    const el = canvas.current!
    const byHand = (e: Event) => {
      const { do: what, at, by, ms } = (e as CustomEvent<Turned>).detail
      if (what === 'hold') table.hold()
      else if (what === 'turn') table.turn(by.x, by.y, ms)
      else table.release()
      if (what === 'tap') act.current(at)
    }
    el.addEventListener('thea:turn', byHand)
    return () => el.removeEventListener('thea:turn', byHand)
  }, [table])

  useEffect(() => {
    const el = canvas.current!
    const pen = el.getContext('2d')!
    const style = getComputedStyle(el)
    const color = (name: string) => style.getPropertyValue(name).trim()
    const [arc, glint, alert] = ['--color-arc', '--color-glint', '--color-alert'].map(color)
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches
    const font = style.fontFamily
    let frame = 0
    let last = performance.now()
    let age = calm ? FORMS_MS : 0

    const draw = (now: number) => {
      frame = requestAnimationFrame(draw)
      const ms = Math.min(50, now - last)
      last = now
      age += ms
      const { model, parts, scale, chosen } = latest.current
      if (!calm) table.step(ms)
      const view = look.current
      const target = opening(scale)
      view.open += (target - view.open) * (1 - Math.exp(-ms / 170))
      view.yaw = table.yaw
      view.pitch = table.pitch
      const sharp = Math.min(3, scale * devicePixelRatio)
      const pixels = Math.round(SIZE * sharp)
      if (el.width !== pixels) el.width = el.height = pixels
      pen.setTransform(sharp, 0, 0, sharp, 0, 0)
      pen.clearRect(0, 0, SIZE, SIZE)
      pen.globalCompositeOperation = 'lighter'
      pen.lineJoin = 'round'
      const there = Math.min(1, age / FORMS_MS)

      const path = (points: Point[]) =>
        points.forEach((p, i) => (i ? pen.lineTo(p.x, p.y) : pen.moveTo(p.x, p.y)))

      // What it hangs over.
      pen.strokeStyle = arc
      pen.lineWidth = 1
      for (const [radius, dash] of [
        [0.62, []],
        [0.8, [2, 7]],
      ] as const) {
        pen.globalAlpha = 0.4 * there
        pen.setLineDash([...dash])
        pen.beginPath()
        path(
          Array.from({ length: 49 }, (_, i) => {
            const a = (i / 48) * 2 * Math.PI
            return project([Math.cos(a) * radius, -1.22, Math.sin(a) * radius], {
              ...view,
              open: 0,
            })
          }),
        )
        pen.stroke()
      }
      pen.setLineDash([])

      for (const piece of model) {
        const lit = chosen === piece.part
        const faded = chosen !== null && !lit
        const hot = (parts[piece.part].load ?? 0) > HOT
        const see = (line: (typeof piece.lines)[0]) =>
          line.map((v) => project(moved(v, piece.away, view.open), view))
        const near = project(moved(piece.middle, piece.away, view.open), view).near
        pen.fillStyle = pen.strokeStyle = hot ? alert : lit ? glint : arc
        pen.globalAlpha = (lit ? 0.16 : faded ? 0.015 : 0.04) * there
        for (const face of piece.faces) {
          pen.beginPath()
          path(see(face))
          pen.fill()
        }
        pen.lineWidth = lit ? 1.8 : 1.1
        pen.globalAlpha = Math.min(1, (lit ? 1 : faded ? 0.22 : 0.6) * near ** 3) * there
        pen.beginPath()
        piece.lines.forEach((line) => path(see(line)))
        pen.stroke()
      }

      // Taken apart, the parts say what they are.
      const said = Math.max(0, (view.open - 0.45) / 0.55) * there
      if (said > 0.02 && parts.length <= MOST_NAMES) {
        pen.globalCompositeOperation = 'source-over'
        pen.font = `500 10px ${font}`
        pen.textBaseline = 'middle'
        const names = parts.map((p, part) => {
          const piece = model.find((m) => m.part === part)!
          return {
            name: p.name,
            part,
            at: project(moved(piece.middle, piece.away, view.open), view),
          }
        })
        // Half of them on each side, or they'd lie on top of each other.
        const across = [...names].sort((a, b) => a.at.x - b.at.x)
        const half = Math.ceil(names.length / 2)
        for (const right of [false, true]) {
          const those = (right ? across.slice(half) : across.slice(0, half)).sort(
            (a, b) => a.at.y - b.at.y,
          )
          const step = Math.min(30, (SIZE - 40) / Math.max(1, those.length))
          let y = 0
          those.forEach(({ name, part, at }, i) => {
            const room = SIZE - 14 - (those.length - 1 - i) * step
            y = Math.min(room, Math.max(at.y, i ? y + step : 14))
            const x = right ? SIZE - 4 : 4
            pen.globalAlpha = said * (chosen === null || chosen === part ? 1 : 0.4)
            pen.fillStyle = glint
            pen.textAlign = right ? 'right' : 'left'
            pen.fillText(name, x, y)
            const from = x + (right ? -1 : 1) * (pen.measureText(name).width + 5)
            pen.globalAlpha *= 0.45
            pen.strokeStyle = arc
            pen.lineWidth = 0.8
            pen.beginPath()
            path([{ x: from, y }, { x: from + (right ? -10 : 10), y }, at])
            pen.stroke()
          })
        }
      }
    }
    frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [table])

  const grip = useRef<{ from: Point; last: Point; ms: number; turned: boolean }>(null)
  const part = chosen === null ? null : parts[chosen]
  return (
    <section className="w-100">
      <h2 className="glow text-xl font-light tracking-tight">{title}</h2>
      <canvas
        ref={canvas}
        data-turn
        role="img"
        aria-label={`Model: ${title}. Parts: ${parts.map((p) => p.name).join(', ')}`}
        className="block size-100 cursor-move touch-none"
        onPointerDown={(e) => {
          if (e.button !== 0) return
          e.currentTarget.setPointerCapture(e.pointerId)
          const at = { x: e.clientX, y: e.clientY }
          grip.current = { from: at, last: at, ms: e.timeStamp, turned: false }
          table.hold()
        }}
        onPointerMove={(e) => {
          const held = grip.current
          if (!held) return
          const at = { x: e.clientX, y: e.clientY }
          held.turned ||= Math.hypot(at.x - held.from.x, at.y - held.from.y) > TAP_PX
          if (!held.turned) return
          table.turn(at.x - held.last.x, at.y - held.last.y, e.timeStamp - held.ms)
          Object.assign(held, { last: at, ms: e.timeStamp })
        }}
        onPointerUp={() => {
          const held = grip.current
          grip.current = null
          table.release()
          if (held && !held.turned) choose(held.from)
        }}
        onPointerCancel={() => {
          grip.current = null
          table.release()
        }}
      />
      <p aria-live="polite" className="min-h-10 text-sm leading-snug">
        {part ? (
          <>
            <span className="font-medium text-glint">{part.name}</span>
            {part.note && <span className="text-muted"> {part.note}</span>}
          </>
        ) : (
          <span className="text-muted">Drag to turn it. Make it bigger to take it apart.</span>
        )}
      </p>
    </section>
  )
}

const box = (name: string, size: Part['size'], at: Part['at'], note = '', load?: number): Part => ({
  name,
  shape: 'box',
  size,
  at,
  tilt: [0, 0, 0],
  repeat: 1,
  note,
  load,
})

/** This computer. How it's built is a drawing; how hard it's working is measured. */
export function ComputerModel({ scale }: { scale: number }) {
  const { data, reload } = useLoaded(theaApi.machine)
  useEffect(() => {
    const timer = setInterval(reload, PC_EVERY_MS)
    return () => clearInterval(timer)
  }, [reload])
  const parts = useMemo(() => {
    const cpu = (data?.cpu ?? 0) / 100
    const memory = data ? data.memoryUsed / data.memory : 0
    const works = data ? `${Math.round(data.cpu)}% busy` : ''
    const fan = (name: string, at: Part['at']): Part => ({
      ...box(name, [1.3, 0.25, 1.3], at),
      shape: 'cylinder',
      tilt: [90, 0, 0],
    })
    return [
      box('Case', [2.4, 5, 5], [0, 0, 0]),
      box('Motherboard', [0.12, 3.6, 3.2], [-0.85, 0.5, -0.4]),
      box('Processor', [0.2, 0.7, 0.7], [-0.68, 1.1, -0.4], works, cpu),
      {
        ...box('Cooler', [1.2, 0.9, 1.2], [-0.05, 1.1, -0.4]),
        shape: 'cylinder',
        tilt: [0, 0, 90],
      },
      box(
        'Memory',
        [0.7, 1.5, 0.35],
        [-0.42, 1.1, 0.75],
        data ? `${Math.round(data.memoryUsed)} of ${Math.round(data.memory)} GB in use` : '',
        memory,
      ),
      box('Graphics card', [1.4, 0.4, 3], [-0.05, -0.5, 0]),
      box('Power supply', [1.9, 0.95, 1.8], [0, -1.95, -1.4]),
      fan('Front fan', [0, 0.9, 2.3]),
      fan('Rear fan', [0, 1.5, -2.3]),
      ...(data?.disks ?? [])
        .slice(0, 4)
        .map((d, i) =>
          box(
            `Disk ${d.name}`,
            [1.4, 0.22, 1],
            [0, -2.2 + i * 0.34, 1.4],
            `${Math.round(d.free)} of ${Math.round(d.size)} GB free`,
            1 - d.free / d.size,
          ),
        ),
    ] satisfies Part[]
  }, [data])
  return <Model title="This computer" parts={parts} scale={scale} />
}
