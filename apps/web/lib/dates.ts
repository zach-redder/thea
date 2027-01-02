/** The API sends local days as plain dates; `new Date('2026-12-24')` would read them as UTC midnight. */
export function localDay(day: string): Date {
  const [y, m, d] = day.split('-').map(Number)
  return new Date(y, m - 1, d)
}

export function formatDay(day: string, options: Intl.DateTimeFormatOptions): string {
  return new Intl.DateTimeFormat(undefined, options).format(localDay(day))
}

let clock: Intl.DateTimeFormat | undefined

export function formatTime(iso: string): string {
  // Making one costs far more than using it.
  clock ??= new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' })
  return clock.format(new Date(iso))
}
