/** Where a key takes you in a list of options. Null: nowhere. */
export function move(key: string, at: number, count: number): number | null {
  if (key === 'ArrowDown') return Math.min(at + 1, count - 1)
  if (key === 'ArrowUp') return Math.max(at - 1, 0)
  if (key === 'Home') return 0
  if (key === 'End') return count - 1
  return null
}

/** The option that begins with what was typed. One letter, again and again, goes through all that begin with it. */
export function typed(text: string, at: number, labels: string[]): number | null {
  const same = [...text].every((c) => c === text[0])
  const word = (same ? text[0] : text).toLowerCase()
  const from = same ? 1 : 0
  for (let step = from; step < labels.length + from; step++) {
    const i = (at + step) % labels.length
    if (labels[i].toLowerCase().startsWith(word)) return i
  }
  return null
}
