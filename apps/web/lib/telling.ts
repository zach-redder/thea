/** What she's saying at this moment, so whatever it's about can light up while she says it. */

export const SAYING_EVENT = 'thea:saying'

const waiting = new Set<ReturnType<typeof setTimeout>>()

/** She begins this sentence in so many milliseconds. */
export function saying(text: string, inMs: number): void {
  const timer = setTimeout(() => {
    waiting.delete(timer)
    window.dispatchEvent(new CustomEvent(SAYING_EVENT, { detail: text }))
  }, inMs)
  waiting.add(timer)
}

/** She was cut short: what was still to come won't be said. */
export function unsaid(): void {
  waiting.forEach(clearTimeout)
  waiting.clear()
}

const SMALL = new Set(
  'a an and are as at be but by for from has have in is it its my of on or our so that the their then there they this to was we will with you your'.split(
    ' ',
  ),
)

const words = (text: string): string[] => [
  ...new Set((text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).filter((w) => !SMALL.has(w))),
]

const same = (a: string, b: string): boolean =>
  a === b || (Math.min(a.length, b.length) >= 4 && (a.startsWith(b) || b.startsWith(a)))

/** Whether a sentence is about this row. Nobody reads out a long title whole. */
export function told(row: string, sentence: string): boolean {
  const names = words(row).filter((w) => !/^\d+$/.test(w))
  const said = words(sentence)
  const hits = names.filter((name) => said.some((w) => same(name, w))).length
  return hits > 0 && (names.length > 3 ? hits >= 2 : hits > names.length / 2)
}
