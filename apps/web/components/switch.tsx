export function Switch({
  on,
  labelledBy,
  disabled = false,
  onToggle,
}: {
  on: boolean
  labelledBy: string
  disabled?: boolean
  onToggle: () => void
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-labelledby={labelledBy}
      disabled={disabled}
      onClick={onToggle}
      className={`relative h-7 w-12 shrink-0 rounded-full border transition-colors duration-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-arc disabled:opacity-40 ${
        on ? 'border-arc bg-arc/30' : 'border-line bg-ink'
      }`}
    >
      <span
        className={`absolute top-1/2 size-5 -translate-y-1/2 rounded-full transition-all duration-300 ${
          on ? 'left-6 bg-glint shadow-[0_0_12px_var(--color-arc)]' : 'left-1 bg-muted'
        }`}
      />
    </button>
  )
}
