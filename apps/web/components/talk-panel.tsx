'use client'

import Link from 'next/link'

import { Composer } from '@/components/composer'
import { Orb } from '@/components/orb'
import { Clock, Readouts } from '@/components/readouts'
import { Transcript } from '@/components/transcript'
import { resting, statusLine } from '@/lib/ears'
import { conversation, useConversation } from '@/lib/conversation'
import { useApiToken } from '@/lib/use-api-token'

/** THEA, full screen: her on one side, the conversation on the other (stacked on a phone). */
export function TalkPanel() {
  const talk = useConversation()
  const token = useApiToken()
  const unpaired = token === null || talk.rejected

  return (
    <section className="grid h-[calc(100dvh-env(safe-area-inset-top)-var(--dock)-1.5rem)] min-h-0 grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)] gap-x-10 lg:grid-cols-[minmax(0,1.25fr)_minmax(24rem,1fr)] lg:grid-rows-1 lg:pt-6">
      <h1 className="sr-only">Talk to THEA</h1>
      <div className="flex min-h-0 flex-col items-center lg:items-stretch">
        <div className="hidden lg:block">
          <Clock />
        </div>
        <div className="flex min-h-0 flex-1 flex-col items-center justify-center">
          <button
            type="button"
            disabled={unpaired}
            onClick={() => conversation.tap()}
            aria-label={
              talk.orb === 'speaking'
                ? 'Interrupt THEA'
                : talk.mode === 'free'
                  ? 'Stop listening'
                  : resting(talk.her)
                    ? 'Wake THEA'
                    : 'Talk to THEA'
            }
            className="rounded-full focus-visible:outline-2 focus-visible:outline-arc"
          >
            <Orb
              state={talk.orb}
              className={`w-[min(30dvh,64vw)] transition-opacity duration-1000 lg:w-[min(62dvh,40vw)] ${
                resting(talk.her) && talk.orb === 'idle' ? 'opacity-35' : ''
              }`}
            />
          </button>
          <p role="status" className="min-h-6 text-sm text-muted lg:text-base">
            {!unpaired && statusLine(talk)}
          </p>
        </div>
        <div className="hidden pt-4 lg:block">{!unpaired && <Readouts />}</div>
      </div>

      <div className="flex min-h-0 flex-col gap-3 lg:frame lg:pb-5">
        {unpaired ? (
          <p className="m-auto max-w-sm px-6 text-center text-muted" role="status">
            This device isn&rsquo;t paired with THEA yet.{' '}
            <Link href="/settings" className="font-semibold text-arc hover:underline">
              Add your token in Settings
            </Link>
            .
          </p>
        ) : (
          <Transcript talk={talk} />
        )}
        {talk.notice && (
          <p role="alert" className="px-1 text-sm text-glint lg:px-6">
            {talk.notice}
          </p>
        )}
        <div className="lg:px-5">
          <Composer talk={talk} disabled={unpaired} />
        </div>
      </div>
    </section>
  )
}
