import type { Mode, PendingApproval, StreamEvent } from '@/lib/api-client'
import type { View } from '@/lib/hologram'
import type { Job } from '@/lib/jobs'

type RoomState = 'idle' | 'listening' | 'hearing' | 'speaking'

/** What reaches every open screen, whoever is talking and wherever (the agent's channels/live.py). */
export type LiveEvent =
  | { type: 'room'; room: string; state: RoomState }
  | { type: 'heard'; room: string; text: string }
  /** She said something nobody asked for. */
  | { type: 'remark'; sessionId: number; text: string; offer?: string | null }
  /** The protocol she offered with a remark has been answered, or was let go. */
  | { type: 'offer_over' }
  /** She was switched, by the dashboard or by asking her. */
  | { type: 'mode'; mode: Mode; by: string }
  /** The camera in the room was switched on or off, or closed for a while. */
  | { type: 'eyes'; on: boolean; watching: boolean; problem: string | null }
  /** Whatever any screen is still saying ends. */
  | { type: 'stop' }
  /** Something she keeps was changed, so what's on screen may be out of date. */
  | { type: 'changed'; area: string; title?: string | null; detail?: string | null }
  /** Something to look at while she talks; the hologram shows it. */
  | { type: 'show'; view: View }
  /** All of her background jobs, whenever something about one changes. */
  | { type: 'jobs'; jobs: Job[] }
  /** Movie night, focus: which protocol is on now. Null: back to normal. */
  | { type: 'protocol'; name: string | null; once?: boolean }
  | StreamEvent

/** A conversation that isn't happening on this screen: the last question asked in a room, and her answer. */
export type Elsewhere = {
  room: RoomState
  turn: {
    question: string
    reply: string | null
    sessionId: number | null
    over: boolean
  } | null
  activity: string | null
  approvals: PendingApproval[]
  orb: 'idle' | 'listening' | 'thinking' | 'speaking'
  hearing: boolean
}

export const ELSEWHERE: Elsewhere = {
  room: 'idle',
  turn: null,
  activity: null,
  approvals: [],
  orb: 'idle',
  hearing: false,
}

function orb({ room, turn }: Elsewhere): Elsewhere['orb'] {
  if (room === 'speaking') return 'speaking'
  if (room === 'hearing') return 'listening'
  if (turn && !turn.over) return 'thinking'
  return room
}

/** The state after one more event. */
export function watch(now: Elsewhere, event: LiveEvent): Elsewhere {
  const next = step(now, event)
  return { ...next, orb: orb(next), hearing: next.room === 'hearing' }
}

function step(now: Elsewhere, event: LiveEvent): Elsewhere {
  const turn = now.turn
  switch (event.type) {
    case 'room':
      return { ...now, room: event.state }
    case 'heard':
      return {
        ...now,
        turn: { question: event.text, reply: null, sessionId: null, over: false },
        activity: null,
        approvals: [],
      }
    case 'session':
      return turn ? { ...now, turn: { ...turn, sessionId: event.sessionId } } : now
    case 'delta':
      return turn ? { ...now, turn: { ...turn, reply: (turn.reply ?? '') + event.text } } : now
    case 'tool':
      return {
        ...now,
        activity: event.status === 'running' ? (event.label ?? 'Working on it') : null,
        // Finished or refused: whatever it asked has been answered, maybe out loud.
        approvals: event.status === 'running' ? now.approvals : [],
      }
    case 'approval':
      return {
        ...now,
        approvals: [...now.approvals.filter((a) => a.approvalId !== event.approvalId), event],
      }
    case 'done':
    case 'error':
      if (!turn) return now
      return {
        ...now,
        turn: {
          ...turn,
          reply: event.type === 'done' ? event.reply : (event.reply ?? event.detail),
          over: true,
        },
        activity: null,
        approvals: [],
      }
    default:
      return now
  }
}
