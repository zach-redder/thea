import type { ReactNode } from 'react'

/** Settings that belong together, on one surface with a line between them. */
export function SettingPanel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="frame px-6 pt-5 pb-2">
      <h2 className="pb-1 text-lg font-semibold">{title}</h2>
      <div className="divide-y divide-line">{children}</div>
    </section>
  )
}

/** One setting: what it's called, what it does right now, and its switch. */
export function SettingRow({
  id,
  title,
  hint,
  bad = false,
  control,
  children,
}: {
  /** Of the title, which names the switch. */
  id: string
  title: string
  hint: ReactNode
  /** The hint says what's wrong. */
  bad?: boolean
  control?: ReactNode
  /** Underneath: what only shows when it's on, say. */
  children?: ReactNode
}) {
  return (
    <div className="flex flex-col gap-3 py-4">
      <div className="flex items-center justify-between gap-6">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h3 id={id} className="font-medium">
            {title}
          </h3>
          <p
            aria-live="polite"
            className={`text-sm text-pretty ${bad ? 'text-alert' : 'text-muted'}`}
          >
            {hint}
          </p>
        </div>
        {control}
      </div>
      {children}
    </div>
  )
}
