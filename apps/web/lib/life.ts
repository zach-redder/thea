import type { LifeMoment } from './api-client.ts'

/** 75 minutes: "1 h 15 min". */
export function span(minutes: number): string {
  const hours = Math.floor(minutes / 60)
  const rest = Math.round(minutes % 60)
  return [hours && `${hours} h`, (rest || !hours) && `${rest} min`].filter(Boolean).join(' ')
}

export type Part = { key: string; title: string; moments: LifeMoment[] }

/** What a day was made of, always in the same order. Anything of an unknown kind simply happened. */
export function parts(moments: LifeMoment[]): Part[] {
  const of = (kind: string) => moments.filter((m) => m.kind === kind)
  const focus = of('focus')
  const minutes = focus.reduce((sum, m) => sum + (m.minutes ?? 0), 0)
  const told = ['task', 'focus', 'habit', 'talk']
  return [
    {
      key: 'happened',
      title: 'Happened',
      moments: moments.filter((m) => !told.includes(m.kind)),
    },
    { key: 'task', title: 'Finished', moments: of('task') },
    { key: 'focus', title: `Focused for ${span(minutes)}`, moments: focus },
    { key: 'habit', title: 'Habits kept', moments: of('habit') },
    { key: 'talk', title: 'Talked with THEA', moments: of('talk') },
  ].filter((p) => p.moments.length > 0)
}

const DAY_MINUTES = 24 * 60

/** Where each moment with a time sits on a line from midnight to midnight, in percent. */
export function onClock(moments: LifeMoment[]) {
  return moments.flatMap((moment) => {
    if (!moment.at) return []
    const at = new Date(moment.at)
    const left = ((at.getHours() * 60 + at.getMinutes()) / DAY_MINUTES) * 100
    const width = Math.min(((moment.minutes ?? 0) / DAY_MINUTES) * 100, 100 - left)
    return [{ moment, left, width }]
  })
}
