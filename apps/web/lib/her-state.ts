import type { Mode } from '@/lib/api-client'

export const MODE_EVENT = 'thea:mode'

/** Tells the light at once, instead of at its next look (a transcript started, for one). */
export const lookAgain = (): void => void window.dispatchEvent(new Event(MODE_EVENT))

/** What the status light is worked out from. */
export type Signals = {
  reachable: boolean
  mode: Mode | null
  recording: boolean
  /** Parts of her that don't answer, by the agent's names for them. */
  down: string[]
  /** What's wrong with a room microphone that should be open. */
  microphone: string | null
}

export type HerState = {
  state: Mode | 'crashed'
  label: string
  detail: string
  recording: boolean
}

const PARTS: Record<string, string> = { postgres: 'database', redis: 'short-term memory' }

export const MODES: { value: Mode; label: string; detail: string }[] = [
  {
    value: 'active',
    label: 'Awake',
    detail: 'Listens for you, answers and speaks up when it matters.',
  },
  {
    value: 'private',
    label: 'Private',
    detail: 'Works as usual, but remembers nothing from now on.',
  },
  { value: 'asleep', label: 'Asleep', detail: 'Only “wake up” gets an answer in a room.' },
  {
    value: 'off',
    label: 'Off',
    detail: 'Microphones closed and nothing runs by itself. Wake her here.',
  },
]

/** Crashed beats every mode: a mode is only true while she's able to keep to it. */
export function herState(signals: Signals | null): HerState | null {
  if (!signals) return null
  const { reachable, mode, recording, down, microphone } = signals
  const crashed = (detail: string): HerState => ({
    state: 'crashed',
    label: 'Crashed',
    detail,
    recording,
  })
  if (!reachable || !mode) return crashed('She doesn’t answer. Check that the agent is running.')
  if (down.length)
    return crashed(`Her ${down.map((d) => PARTS[d] ?? d).join(' and ')} doesn’t answer.`)
  if (microphone && mode !== 'off') return crashed(microphone)
  const { label, detail } = MODES.find((m) => m.value === mode) ?? MODES[0]
  return recording
    ? { state: mode, label: 'Writing', detail: 'Writing down what’s said in the room.', recording }
    : { state: mode, label, detail, recording }
}
