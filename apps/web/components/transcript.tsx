'use client'

import { useCallback, useEffect, useRef, useState } from 'react'

import { ApprovalCard } from '@/components/approval-card'
import { Icon } from '@/components/icons'
import { conversation, type Conversation } from '@/lib/conversation'

// This close to the end counts as "at the end": a line of text arriving mustn't unstick it.
const NEAR_END_PX = 80

/** The conversation. It follows new words as they arrive, unless you've scrolled up to read. */
export function Transcript({ talk }: { talk: Conversation }) {
  const box = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLOListElement>(null)
  const following = useRef(true)
  const [away, setAway] = useState(false)

  const toEnd = useCallback((behavior: ScrollBehavior = 'instant') => {
    following.current = true
    box.current?.scrollTo({ top: box.current.scrollHeight, behavior })
  }, [])

  // Anything that changes the height (a streamed word, an approval, the phone's keyboard) lands here.
  useEffect(() => {
    if (!box.current || !list.current) return
    const watch = new ResizeObserver(() => {
      if (following.current) toEnd()
    })
    watch.observe(box.current)
    watch.observe(list.current)
    return () => watch.disconnect()
  }, [toEnd])

  // Saying something yourself always brings you back to the end.
  const yours = talk.lines.findLast((l) => l.from === 'you')?.id
  useEffect(() => toEnd(), [yours, toEnd])

  return (
    <div className="relative min-h-0 flex-1">
      <div
        ref={box}
        onScroll={(e) => {
          const { scrollHeight, scrollTop, clientHeight } = e.currentTarget
          following.current = scrollHeight - scrollTop - clientHeight < NEAR_END_PX
          setAway(!following.current)
        }}
        className="relative h-full overflow-y-auto overscroll-contain px-1 lg:px-6"
        tabIndex={0}
        role="region"
        aria-label="Conversation"
      >
        <ol
          ref={list}
          className="flex min-h-full flex-col justify-end gap-4 py-4"
          aria-live="polite"
        >
          {talk.lines.length === 0 && (
            <li className="my-auto text-center text-muted">Nothing said yet today. Go ahead.</li>
          )}
          {talk.lines.map((line) =>
            line.from === 'you' ? (
              <li
                key={line.id}
                className="max-w-[85%] self-end rounded-2xl rounded-br-md bg-arc/15 px-4 py-2.5 leading-relaxed break-words whitespace-pre-wrap"
              >
                <span className="sr-only">You: </span>
                {line.text}
              </li>
            ) : (
              <li
                key={line.id}
                className="max-w-[72ch] self-start border-l-2 border-arc/60 py-0.5 pr-6 pl-4 leading-relaxed break-words whitespace-pre-wrap"
              >
                <span className="sr-only">THEA: </span>
                {line.text}
              </li>
            ),
          )}
          {talk.activity && (
            <li className="self-start pl-4 text-sm font-medium" role="status">
              <span className="tool-scan">{talk.activity}…</span>
            </li>
          )}
          {talk.approvals.map((approval) => (
            <ApprovalCard
              key={approval.approvalId}
              approval={approval}
              busy={talk.deciding === approval.approvalId}
              onDecide={(approved) => void conversation.decide(approval, approved)}
            />
          ))}
        </ol>
      </div>
      {away && (
        <button
          type="button"
          onClick={() => toEnd('smooth')}
          className="absolute bottom-3 left-1/2 flex min-h-11 -translate-x-1/2 items-center gap-2 rounded-full border border-arc/50 bg-panel px-5 text-sm font-semibold shadow-[0_0_24px_-8px_var(--color-arc)] focus-visible:outline-2 focus-visible:outline-arc"
        >
          <Icon name="down" className="size-4" />
          Latest
        </button>
      )}
    </div>
  )
}
