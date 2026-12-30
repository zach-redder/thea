'use client'

import { useState } from 'react'

import { Icon } from '@/components/icons'
import { theaApi } from '@/lib/api-client'
import { formatTime } from '@/lib/dates'
import { far, took, type Job } from '@/lib/jobs'
import { errorText } from '@/lib/use-loaded'
import { useNow } from '@/lib/use-now'

const PRESS =
  'min-h-9 rounded-full border border-arc/60 px-4 text-sm font-medium text-glint transition-colors hover:bg-arc/20 focus-visible:outline-2 focus-visible:outline-arc disabled:opacity-50'

function standing(job: Job): string {
  if (job.state === 'paused') return 'Stopped'
  if (job.state === 'failed') return 'Didn’t work out'
  if (job.state === 'done') return 'Done'
  return job.steps.length ? `${job.done} of ${job.steps.length}` : 'Making a plan'
}

/** One of her background jobs: how far it is, what she's at, what she found. */
export function JobCard({ job }: { job: Job }) {
  const now = useNow(30_000)?.getTime() ?? 0
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const going = job.state === 'running'
  const share = far(job)

  async function press() {
    setBusy(true)
    setFailed('')
    try {
      await (going ? theaApi.stopJob(job.id) : theaApi.continueJob(job.id))
    } catch (err) {
      setFailed(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="w-full" data-job={job.state}>
      <div className="flex items-baseline justify-between gap-4">
        <h2 className="glow text-lg leading-snug font-medium text-pretty">{job.title}</h2>
        <p
          className={`shrink-0 text-sm tabular-nums ${job.state === 'failed' ? 'text-alert' : 'text-glint'}`}
        >
          {standing(job)}
        </p>
      </div>
      <div
        role="progressbar"
        aria-label={job.title}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={share === null ? undefined : Math.round(share * 100)}
        className="job-bar mt-3"
        data-going={going || undefined}
      >
        {(job.steps.length ? job.steps : ['']).map((step, i) => (
          <span
            key={i}
            data-step={
              job.state === 'done' || i < job.done
                ? 'done'
                : i === job.done && going
                  ? 'now'
                  : 'next'
            }
          />
        ))}
      </div>
      {going && (
        <p className="mt-2 truncate text-sm" role="status">
          <span className="tool-scan">{job.now || 'Thinking'}</span>
        </p>
      )}
      {job.steps.length > 0 && job.state !== 'done' && (
        <ol className="mt-3 flex flex-col gap-1.5">
          {job.steps.map((step, i) => {
            const [done, at] = [i < job.done, i === job.done]
            return (
              <li
                key={i}
                aria-current={at ? 'step' : undefined}
                className={`flex items-center gap-2.5 text-sm transition-opacity duration-500 ${done ? 'opacity-55' : at ? 'font-medium' : 'text-muted'}`}
              >
                <span
                  className={`grid size-5 shrink-0 place-items-center rounded-full border transition-colors duration-500 ${done ? 'border-arc bg-arc text-ink' : at ? 'border-glint shadow-[0_0_10px_var(--color-arc)]' : 'border-line'}`}
                >
                  {done && <Icon name="check" className="size-3.5" />}
                </span>
                {step}
              </li>
            )
          })}
        </ol>
      )}
      {job.report ? (
        <p className="mt-3 leading-snug text-pretty whitespace-pre-wrap">{job.report}</p>
      ) : (
        job.notes.length > 0 && (
          <ul className="mt-3 flex flex-col gap-1.5 border-l border-arc/50 pl-3">
            {job.notes.slice(-3).map((note) => (
              <li key={note} className="line-clamp-2 text-sm text-muted">
                {note}
              </li>
            ))}
          </ul>
        )
      )}
      <div className="mt-3 flex items-center justify-between gap-4">
        <p className="text-sm text-muted tabular-nums">
          {job.tellAt && !job.told
            ? `${job.state === 'done' ? 'You’ll hear it' : 'For'} ${formatTime(job.tellAt)}`
            : now > 0 && took(job, now)}
        </p>
        {job.state !== 'done' && (
          <button type="button" disabled={busy} onClick={() => void press()} className={PRESS}>
            {going ? 'Stop' : 'Continue'}
          </button>
        )}
      </div>
      {failed && (
        <p role="alert" className="mt-2 text-sm text-alert">
          {failed}
        </p>
      )}
    </section>
  )
}
