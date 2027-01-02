'use client'

import { useEffect, useRef, useState } from 'react'

import { Columns } from '@/components/columns'
import { DeviceTile } from '@/components/device-tile'
import { LoadGate } from '@/components/load-gate'
import { type Home, type HomeAct, type HomeDevice, theaApi } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { errorText, useLoaded } from '@/lib/use-loaded'

const REFRESH_MS = 5000

/** What a tap will do, shown until the house confirms it. */
function expected(home: Home, act: HomeAct): Home {
  const change = (d: HomeDevice): HomeDevice => {
    if (d.id !== act.device) return d
    const on = act.action === 'turn_on' ? true : act.action === 'turn_off' ? false : d.on
    return {
      ...d,
      on,
      brightnessPercent: act.brightnessPercent ?? d.brightnessPercent,
      targetTemperature: act.temperature ?? d.targetTemperature,
    }
  }
  return { ...home, rooms: home.rooms.map((r) => ({ ...r, devices: r.devices.map(change) })) }
}

function summary(devices: HomeDevice[]): string {
  const lights = devices.filter((d) => d.kind === 'light')
  const lit = lights.filter((d) => d.on).length
  const temperature = devices.find((d) => d.temperature !== null)?.temperature
  const parts = [
    lights.length === 0 ? '' : lit === 0 ? 'Lights off' : `${lit} of ${lights.length} lights on`,
    temperature == null ? '' : `${temperature}°`,
  ]
  return parts.filter(Boolean).join(', ')
}

export function HouseBoard() {
  const { data, setData, state, error, reload } = useLoaded(theaApi.home)
  const [problem, setProblem] = useState('')
  const [asking, setAsking] = useState<string | null>(null) // a scene waiting for its second yes
  const pending = useRef(0)

  useEffect(() => {
    const timer = setInterval(() => {
      // Not while a tap is on its way: an older answer would flick the switch back.
      if (document.visibilityState === 'visible' && pending.current === 0) reload()
    }, REFRESH_MS)
    return () => clearInterval(timer)
  }, [reload])

  async function act(body: HomeAct) {
    if (!data) return
    setProblem('')
    setAsking(null)
    setData(expected(data, body))
    pending.current += 1
    try {
      const now = await theaApi.homeAct(body)
      if (pending.current === 1) setData(now)
      play('confirm')
    } catch (err) {
      setProblem(errorText(err))
      reload()
    } finally {
      pending.current -= 1
    }
  }

  if (!data) return <LoadGate state={state} error={error} onRetry={reload} />
  if (!data.configured)
    return (
      <p className="max-w-prose text-muted">
        No house is connected yet. Set up Home Assistant, then add HOME_ASSISTANT_URL and
        HOME_ASSISTANT_TOKEN to the .env file. Your rooms, devices and scenes will show up here.
      </p>
    )

  return (
    <div className="flex flex-col gap-8">
      {(problem || data.problem) && (
        <p role="alert" className="text-sm text-alert">
          {problem || data.problem}
        </p>
      )}
      {data.scenes.length > 0 && (
        <section aria-label="Scenes" className="flex flex-wrap gap-3">
          {data.scenes.map((s) => (
            <button
              key={s.id}
              type="button"
              onClick={() =>
                s.asks && asking !== s.id
                  ? setAsking(s.id)
                  : void act({ device: s.id, action: 'turn_on', confirmed: s.asks })
              }
              onBlur={() => setAsking(null)}
              className={`min-h-12 rounded-full border px-5 font-semibold transition-colors duration-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc ${
                asking === s.id
                  ? 'border-arc bg-arc text-ink'
                  : 'border-line bg-panel text-text hover:border-arc active:bg-arc/25'
              }`}
            >
              {asking === s.id ? `Run ${s.name}? It can lock or unlock.` : s.name}
            </button>
          ))}
        </section>
      )}
      <Columns
        width={360}
        items={data.rooms.map((room) => {
          const lights = room.devices.filter((d) => d.kind === 'light')
          const glow = lights.length ? lights.filter((d) => d.on).length / lights.length : 0
          return {
            key: room.name,
            tall: 1 + room.devices.length / 2,
            card: (
              <section
                aria-label={room.name}
                className="frame flex flex-col gap-4 p-5 transition-shadow duration-700"
                style={{
                  boxShadow: `inset 0 6rem 6rem -5rem color-mix(in oklab, var(--color-glint) ${Math.round(glow * 45)}%, transparent)`,
                }}
              >
                <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                  <h2 className="text-lg font-semibold">{room.name}</h2>
                  <p className="text-sm text-muted">
                    {room.name === data.youAreIn ? 'You’re here. ' : ''}
                    {summary(room.devices)}
                  </p>
                </div>
                <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {room.devices.map((d) => (
                    <DeviceTile key={d.id} device={d} onAct={(body) => void act(body)} />
                  ))}
                </ul>
              </section>
            ),
          }
        })}
      />
    </div>
  )
}
