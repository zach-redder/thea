/** What she has learned, in words. The kinds are the agent's (runtime/moments.py, companion.py, preparing.py). */

const KINDS: Record<string, string> = {
  urgent: 'Something urgent on your screen',
  helpful: 'Something useful about your screen',
  screen: 'A remark about your screen',
  sight: 'Something about you in the room',
  back: 'What you missed',
  late: 'How late it is',
  long: 'Taking a break',
  thought: 'Something that occurs to her',
  followup: 'How something went',
  connect: 'Putting two things together',
  offer: 'Offering a protocol',
  prepared: 'Having things open for you',
  draft: 'Replies in your drafts',
}

export const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

export const kindName = (kind: string) => KINDS[kind] ?? capital(kind.replaceAll('_', ' '))

/** How often she still brings it up. */
export function often(willing: number): string {
  if (willing >= 0.95) return 'As usual'
  if (willing >= 0.6) return 'A bit less'
  if (willing >= 0.3) return 'Much less'
  return 'Hardly ever'
}
