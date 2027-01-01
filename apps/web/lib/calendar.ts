/** Plain local dates (YYYY-MM-DD) for the calendar. */

import { localDay } from './dates.ts'

const WEEK = 7

export function plainDay(date: Date): string {
  const two = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`
}

export function addDays(day: string, count: number): string {
  const date = localDay(day)
  date.setDate(date.getDate() + count)
  return plainDay(date)
}

/** The same day some months on, or the last of that month if it's shorter. */
export function addMonths(day: string, count: number): string {
  const date = localDay(day)
  const last = new Date(date.getFullYear(), date.getMonth() + count + 1, 0)
  return plainDay(
    new Date(last.getFullYear(), last.getMonth(), Math.min(date.getDate(), last.getDate())),
  )
}

/** The weeks that cover the month this day is in, Monday first. */
export function monthDays(day: string): string[] {
  const date = localDay(day)
  const first = plainDay(new Date(date.getFullYear(), date.getMonth(), 1))
  const length = new Date(date.getFullYear(), date.getMonth() + 1, 0).getDate()
  const before = (localDay(first).getDay() + WEEK - 1) % WEEK
  const weeks = Math.ceil((before + length) / WEEK)
  return Array.from({ length: weeks * WEEK }, (_, i) => addDays(first, i - before))
}
