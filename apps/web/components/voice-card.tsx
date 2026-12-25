'use client'

import { useEffect, useState } from 'react'

import { theaApi, type VoicePrint } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { errorText, useLoaded } from '@/lib/use-loaded'

const REFRESH_MS = 1000

const MAIN =
  'min-h-11 rounded-full border border-arc bg-arc/20 px-5 text-sm font-semibold text-glint transition-colors hover:bg-arc/30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc'
const QUIET =
  'min-h-11 rounded-full border border-line px-5 text-sm font-semibold text-text transition-colors hover:border-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc'

const READING = [
  'This is my voice. I want you to know it when you hear it, and to leave everyone else alone.',
  'In the morning I like the house quiet, the coffee strong and the news short.',
  'Remind me about the things I said I would do, even the ones I hoped you had forgotten.',
  'Some days I talk fast because an idea will not wait. Other days I take my time.',
  'If the music is too loud, turn it down a little, and tell me what I missed.',
  'That should be enough for you to recognize me from across the room.',
]

function hint({ available, known, learning, problem }: VoicePrint): string {
  if (problem) return problem
  if (!available) return 'This needs a computer that’s set up as a room.'
  if (learning) return 'Read this out loud near the room microphone, the way you normally talk.'
  return known
    ? 'She can tell you from other people. She’ll chat with them, but only you can have her do things or hear anything about you.'
    : 'She answers anyone who says her name. Teach her your voice, and only you can have her do things or hear anything about you.'
}

/** Teaches her Zach's voice through the room microphone, or makes her forget it. */
export function VoiceCard() {
  const { data, setData, state, error, reload } = useLoaded(theaApi.voicePrint)
  const [failed, setFailed] = useState('')
  const learning = data?.learning ?? false

  useEffect(() => {
    if (!learning) return
    const timer = setInterval(reload, REFRESH_MS)
    return () => clearInterval(timer)
  }, [learning, reload])

  async function tell(what: 'learn' | 'cancel' | 'forget') {
    setFailed('')
    try {
      setData(await theaApi.setVoicePrint(what))
      play(what === 'learn' ? 'confirm' : 'dismiss')
    } catch (err) {
      setFailed(errorText(err))
    }
  }

  if (state === 'unpaired') return null
  const wrong = failed || (state === 'error' && error) || ''
  return (
    <section aria-labelledby="voice-label" className="flex flex-col gap-4 frame px-5 py-4">
      <div className="flex flex-col gap-1">
        <h2 id="voice-label" className="font-semibold">
          Knows your voice
        </h2>
        <p
          aria-live="polite"
          className={`text-sm ${wrong || data?.problem ? 'text-alert' : 'text-muted'}`}
        >
          {wrong || (data ? hint(data) : 'Checking.')}
        </p>
      </div>

      {data && learning && (
        <>
          <div className="flex flex-col gap-2 leading-relaxed">
            {READING.map((line) => (
              <p key={line}>{line}</p>
            ))}
          </div>
          <div
            role="progressbar"
            aria-label="How much she has heard"
            aria-valuemin={0}
            aria-valuemax={data.needed}
            aria-valuenow={data.seconds}
            className="h-1.5 overflow-hidden rounded-full bg-line"
          >
            <div
              className="h-full rounded-full bg-arc transition-[width] duration-500 motion-reduce:transition-none"
              style={{ width: `${(100 * data.seconds) / (data.needed || 1)}%` }}
            />
          </div>
        </>
      )}

      {data?.available && (
        <div className="flex flex-wrap gap-3">
          {learning ? (
            <button type="button" className={QUIET} onClick={() => void tell('cancel')}>
              Cancel
            </button>
          ) : (
            <button type="button" className={MAIN} onClick={() => void tell('learn')}>
              {data.known ? 'Teach her again' : 'Teach her my voice'}
            </button>
          )}
          {data.known && !learning && (
            <button type="button" className={QUIET} onClick={() => void tell('forget')}>
              Forget my voice
            </button>
          )}
        </div>
      )}
    </section>
  )
}
