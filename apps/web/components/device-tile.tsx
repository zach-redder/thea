'use client'

import { useState } from 'react'

import type { HomeAct, HomeDevice } from '@/lib/api-client'

type Props = { device: HomeDevice; onAct: (act: HomeAct) => void }

const BUTTON =
  'min-h-11 rounded-full px-4 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc'

function reading(d: HomeDevice): string {
  if (!d.reachable) return 'Not responding'
  if (d.kind === 'climate')
    return d.targetTemperature === null ? d.state : `Set to ${d.targetTemperature}°`
  if (d.kind === 'binary_sensor') {
    if (d.sensor === 'motion' || d.sensor === 'occupancy') return d.on ? 'Movement' : 'Quiet'
    return d.on ? 'Open' : 'Closed'
  }
  if (d.kind === 'light' && d.on && d.brightnessPercent !== null)
    return `On, ${d.brightnessPercent}%`
  const state = d.state.replaceAll('_', ' ')
  const shown = d.actions.includes('turn_on') && !d.asks ? (d.on ? 'On' : 'Off') : state
  return `${shown[0]?.toUpperCase() ?? ''}${shown.slice(1)}${d.unit ?? ''}`
}

/** The one thing a tap on a lock or door would do now. */
function doorAction(d: HomeDevice): { action: string; label: string } {
  if (d.kind === 'lock')
    return d.state === 'locked'
      ? { action: 'unlock', label: 'Unlock' }
      : { action: 'lock', label: 'Lock' }
  return d.state === 'closed'
    ? { action: 'open_cover', label: 'Open' }
    : { action: 'close_cover', label: 'Close' }
}

export function DeviceTile({ device: d, onAct }: Props) {
  const [asking, setAsking] = useState(false)
  const [level, setLevel] = useState<number | null>(null) // while the slider is being dragged

  const name = (
    <span className="min-w-0">
      <span className="block font-semibold break-words">{d.name}</span>
      <span className="block text-sm text-muted">{reading(d)}</span>
    </span>
  )
  const box = `rounded-xl border transition-colors duration-300 ${
    d.on && d.actions.length > 0 && !d.asks ? 'border-arc/60 bg-arc/15' : 'border-line bg-ink/40'
  }`

  if (d.asks) {
    const { action, label } = doorAction(d)
    return (
      <li className={`${box} flex flex-col gap-3 p-4 sm:col-span-2`}>
        <div className="flex items-center justify-between gap-4">
          {name}
          {!asking && (
            <button
              type="button"
              disabled={!d.reachable}
              onClick={() => setAsking(true)}
              className={`${BUTTON} border border-line hover:border-arc disabled:opacity-40`}
            >
              {label}
            </button>
          )}
        </div>
        {asking && (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-sm">
              {label} {d.name}?
            </span>
            <span className="flex gap-2">
              <button
                type="button"
                autoFocus
                onClick={() => setAsking(false)}
                className={`${BUTTON} border border-line`}
              >
                Don&rsquo;t
              </button>
              <button
                type="button"
                onClick={() => {
                  setAsking(false)
                  onAct({ device: d.id, action, confirmed: true })
                }}
                className={`${BUTTON} bg-arc text-ink`}
              >
                {label}
              </button>
            </span>
          </div>
        )}
      </li>
    )
  }

  if (d.kind === 'climate' && d.targetTemperature !== null) {
    const target = d.targetTemperature
    const step = (by: number) =>
      onAct({ device: d.id, action: 'set_temperature', temperature: target + by })
    return (
      <li className={`${box} flex items-center justify-between gap-3 p-4 sm:col-span-2`}>
        {name}
        <span className="flex gap-2">
          <button
            type="button"
            aria-label={`${d.name} one degree cooler`}
            onClick={() => step(-1)}
            className={`${BUTTON} border border-muted/60 bg-ink/40 text-lg hover:border-arc`}
          >
            −
          </button>
          <button
            type="button"
            aria-label={`${d.name} one degree warmer`}
            onClick={() => step(1)}
            className={`${BUTTON} border border-muted/60 bg-ink/40 text-lg hover:border-arc`}
          >
            +
          </button>
        </span>
      </li>
    )
  }

  if (!d.actions.includes('turn_on')) return <li className={`${box} p-4`}>{name}</li>

  const dims = d.kind === 'light' && d.on && d.brightnessPercent !== null
  const commit = () => {
    if (level === null) return
    onAct({ device: d.id, action: 'turn_on', brightnessPercent: level })
    setLevel(null)
  }
  return (
    <li className={`${box} flex flex-col`}>
      <button
        type="button"
        aria-pressed={d.on}
        disabled={!d.reachable}
        onClick={() => onAct({ device: d.id, action: d.on ? 'turn_off' : 'turn_on' })}
        className="flex min-h-18 w-full items-center justify-between gap-3 rounded-xl px-4 py-4 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40"
      >
        {name}
        <span
          aria-hidden
          className={`size-3 shrink-0 rounded-full transition-all duration-300 ${
            d.on ? 'bg-glint shadow-[0_0_14px_var(--color-arc)]' : 'border border-muted'
          }`}
        />
      </button>
      {dims && (
        <input
          type="range"
          min={1}
          max={100}
          aria-label={`${d.name} brightness`}
          value={level ?? d.brightnessPercent ?? 100}
          onChange={(e) => setLevel(Number(e.target.value))}
          onPointerUp={commit}
          onKeyUp={commit}
          onBlur={commit}
          className="mx-4 mb-3 h-6 accent-arc"
        />
      )}
    </li>
  )
}
