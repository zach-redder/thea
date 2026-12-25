import type { RecordField, RecordValue } from '@/lib/api-client'

/** Each kind of record in Zach's words. What isn't here isn't shown. */
export const ABOUT: { kind: string; title: string; blurb: string; add: string }[] = [
  { kind: 'profile', title: 'You', blurb: 'The basics.', add: '' },
  {
    kind: 'people',
    title: 'People',
    blurb: 'Family, friends, anyone you mention.',
    add: 'a person',
  },
  {
    kind: 'interests',
    title: 'Likes',
    blurb: 'What you enjoy, follow and collect.',
    add: 'a like',
  },
  { kind: 'goals', title: 'Goals', blurb: 'What you’re working toward.', add: 'a goal' },
  { kind: 'projects', title: 'Projects', blurb: 'What you’re building.', add: 'a project' },
  { kind: 'personality', title: 'Personality', blurb: 'What drives and drains you.', add: '' },
  { kind: 'style', title: 'Taste', blurb: 'What looks right to you, and what doesn’t.', add: '' },
  { kind: 'situation', title: 'Life right now', blurb: 'Where you live, how you work.', add: '' },
  { kind: 'places', title: 'Places', blurb: 'Where you go often, and favorites.', add: 'a place' },
  { kind: 'items', title: 'Belongings', blurb: 'Books, LEGO, gear.', add: 'a thing' },
  { kind: 'devices', title: 'Devices', blurb: 'Computers, phones, sound.', add: 'a device' },
  {
    kind: 'vehicles',
    title: 'Vehicles',
    blurb: 'And when they’re due for service.',
    add: 'a vehicle',
  },
  { kind: 'skills', title: 'Skills', blurb: 'What you’re good at or learning.', add: 'a skill' },
  {
    kind: 'documents',
    title: 'Documents',
    blurb: 'Where they’re kept, when they expire.',
    add: 'a document',
  },
]

export type Draft = Record<string, string>

const LABELS: Record<string, string> = {
  interest_name: 'What',
  project_name: 'Name',
  item_name: 'What',
  skill_name: 'Skill',
  relationship_type: 'Who they are to you',
  type: 'Type',
}

export function label(name: string): string {
  const words = LABELS[name] ?? name.replaceAll('_', ' ')
  return words[0].toUpperCase() + words.slice(1)
}

/** A value the way it's typed into the form. */
export function shown(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'boolean') return value ? 'yes' : 'no'
  return Array.isArray(value) ? value.join(', ') : String(value)
}

const plain = (value: unknown) =>
  typeof value !== 'object' || (Array.isArray(value) && value.every((v) => typeof v === 'string'))

/** What's known about it besides its name, in one line. */
export function summary(values: RecordValue[], name: string): string {
  return values
    .filter((v) => v.name !== name && plain(v.value))
    .map((v) => `${label(v.name)}: ${shown(v.value)}`)
    .join('. ')
}

function parsed(type: RecordField['type'], text: string): unknown {
  if (!text) return null
  if (type === 'number') return Number(text)
  if (type === 'yes_no') return text === 'yes'
  if (type === 'words')
    return text
      .split(',')
      .map((w) => w.trim())
      .filter(Boolean)
  return text
}

/** The fields that were changed, ready to save. */
export function changes(fields: RecordField[], before: Draft, now: Draft): Record<string, unknown> {
  const changed = fields.filter(
    (f) => f.type !== 'other' && (now[f.name] ?? '').trim() !== (before[f.name] ?? '').trim(),
  )
  return Object.fromEntries(changed.map((f) => [f.name, parsed(f.type, now[f.name].trim())]))
}
