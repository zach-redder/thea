import Link from 'next/link'

/** THEA, still here on every other page: tap to talk. */
export function MiniOrb() {
  return (
    <Link
      href="/"
      aria-label="Talk to THEA"
      className="flex size-11 items-center justify-center rounded-full focus-visible:outline-2 focus-visible:outline-arc"
    >
      <span
        aria-hidden
        className="relative size-7 animate-[breathe_5s_ease-in-out_infinite] rounded-full bg-radial-[at_35%_30%] from-arc to-arc/20 shadow-[0_0_14px_var(--color-arc)]"
      />
    </Link>
  )
}
