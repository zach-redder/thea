'use client'

import { type FormEvent, useState } from 'react'

import type { MemoryDraft } from '@/lib/api-client'
import { errorText } from '@/lib/use-loaded'

const IMPORTANCE = ['A passing detail', 'Minor', 'Useful', 'Important', 'A life event']

/** Write a memory yourself, or put one right. */
export function MemoryForm({
  draft,
  action,
  onSave,
  onCancel,
}: {
  draft?: MemoryDraft
  action: string
  onSave: (draft: MemoryDraft) => Promise<void>
  onCancel: () => void
}) {
  const [content, setContent] = useState(draft?.content ?? '')
  const [salience, setSalience] = useState(draft?.salience ?? 3)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setFailed('')
    try {
      await onSave({ content: content.trim(), salience })
    } catch (err) {
      setFailed(errorText(err))
      setBusy(false)
    }
  }

  return (
    <form
      onSubmit={(e) => void save(e)}
      onKeyDown={(e) => e.key === 'Escape' && onCancel()}
      className="flex flex-col gap-3 rounded-xl border border-arc/40 bg-panel/80 p-4"
    >
      <label className="flex flex-col gap-1 text-sm text-muted">
        What she should remember
        <textarea
          autoFocus
          value={content}
          onChange={(e) => setContent(e.target.value)}
          maxLength={400}
          rows={3}
          required
          className="w-full rounded-xl border border-line bg-ink/60 px-4 py-2.5 text-[15px] placeholder:text-muted/80 focus:border-arc focus:shadow-[0_0_0_4px_color-mix(in_oklab,var(--color-arc)_15%,transparent)] focus:outline-none resize-y text-text"
        />
      </label>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm text-muted">
          Importance
          <select
            value={salience}
            onChange={(e) => setSalience(Number(e.target.value))}
            className="min-h-11 rounded-full border border-line bg-ink px-4 text-text focus:border-arc focus:outline-none"
          >
            {IMPORTANCE.map((word, i) => (
              <option key={word} value={i + 1}>
                {word}
              </option>
            ))}
          </select>
        </label>
        <span className="ml-auto flex gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="min-h-11 rounded-full px-4 text-sm font-semibold text-muted hover:text-text focus-visible:outline-2 focus-visible:outline-arc"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={busy || !content.trim()}
            className="min-h-11 rounded-full border border-arc bg-arc/20 px-5 text-sm font-semibold text-glint transition-colors hover:bg-arc/30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40"
          >
            {action}
          </button>
        </span>
      </div>
      {failed && (
        <p role="alert" className="text-sm text-alert">
          {failed}
        </p>
      )}
    </form>
  )
}
