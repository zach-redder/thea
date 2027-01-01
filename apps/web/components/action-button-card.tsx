'use client'

import { useState } from 'react'

import { ACTION_BUTTON_URL } from '@/lib/api-client'
import { play } from '@/lib/sound'
import { useApiToken } from '@/lib/use-api-token'

const BUTTON =
  'min-h-11 rounded-full border border-arc bg-arc/20 px-5 text-sm font-semibold text-glint transition-colors hover:bg-arc/30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc'

/** The two values the iPhone Shortcut needs, copied instead of typed. */
export function ActionButtonCard() {
  const token = useApiToken()
  const [said, setSaid] = useState('')

  async function copy(value: string, done: string) {
    try {
      await navigator.clipboard.writeText(value)
      play('confirm')
      setSaid(done)
    } catch {
      setSaid('Couldn\u2019t copy. Tap the button again.')
    }
  }

  if (!token) return null
  return (
    <section aria-labelledby="action-button" className="flex flex-col gap-4 frame p-6">
      <div className="flex flex-col gap-1">
        <h2 id="action-button" className="text-lg font-semibold">
          iPhone Action button
        </h2>
        <p className="text-sm text-muted">
          Press it, say what you want, and THEA does it and answers out loud. Open this page on your
          iPhone and copy these into the Shortcut. The key gives full access to THEA, so don&rsquo;t
          share the Shortcut with anyone.
        </p>
      </div>
      <div className="flex flex-wrap gap-3">
        <button
          type="button"
          className={BUTTON}
          onClick={() => void copy(ACTION_BUTTON_URL, 'Address copied.')}
        >
          Copy address
        </button>
        <button
          type="button"
          className={BUTTON}
          onClick={() => void copy(`Bearer ${token}`, 'Key copied.')}
        >
          Copy key
        </button>
      </div>
      <p role="status" className="text-sm text-muted empty:hidden">
        {said}
      </p>
    </section>
  )
}
