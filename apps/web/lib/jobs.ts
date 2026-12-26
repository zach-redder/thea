/** Her background jobs, as the screens show them (services/agent: channels/live.py JobView). */

export type Job = {
  id: string
  title: string
  state: 'running' | 'paused' | 'done' | 'failed'
  steps: string[]
  /** How many of the steps. */
  done: number
  /** What she's doing on it this minute. */
  now: string
  notes: string[]
  report: string
  told: boolean
  /** When Zach asked to hear about it. */
  tellAt: string | null
  startedAt: string
  endedAt: string | null
}

/** 0 to 1. Null: at it, without a plan yet. */
export function far(job: Job): number | null {
  if (job.state === 'done') return 1
  if (job.steps.length === 0) return job.state === 'running' ? null : 0
  const within = job.state === 'running' && job.done < job.steps.length ? 0.35 : 0
  return (job.done + within) / job.steps.length
}

/** Which ones to bring up by themselves: new ones, and those that stopped, ended or went on. */
export const news = (before: Job[], now: Job[]): string[] =>
  now.filter((j) => before.find((b) => b.id === j.id)?.state !== j.state).map((j) => j.id)

export function took(job: Job, now: number): string {
  const until = job.endedAt ? Date.parse(job.endedAt) : now
  const minutes = Math.floor((until - Date.parse(job.startedAt)) / 60_000)
  if (minutes < 1) return 'under a minute'
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}
