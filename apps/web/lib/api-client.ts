import { keysToCamel, keysToSnake } from '@/lib/case-convert'
import type { WorkshopView } from '@/lib/hologram'
import type { Job } from '@/lib/jobs'
import { inHologram } from '@/lib/layer'
import type { LiveEvent } from '@/lib/live'

// Contract: services/agent/src/thea_agent/api/v1/schemas.py (docs/api.md).

const LIVE_RETRY_MS = 1_000

export type Health = { status: 'ok'; service: string; version: string }

export type Channel = 'web' | 'phone' | 'desktop' | 'voice'

export type ChatRequest = {
  message: string
  sessionId?: number
  channel?: Channel
  speak?: boolean
}

export type ChatResponse = {
  sessionId: number
  reply: string
  createdAt: string
  degraded: boolean
}

export type ToolStatus =
  'running' | 'done' | 'error' | 'denied' | 'timeout' | 'stopped' | 'unavailable'

/** Something THEA wants to do that waits for a yes (writes: messages, events, comments...). */
export type PendingApproval = {
  approvalId: string
  sessionId: number
  tool: string
  summary: string
  arguments: Record<string, unknown>
  expiresAt: string
}

/**
 * One streamed turn: `session`, then `delta`s, then `done` or `error` (same payloads as the WebSocket).
 * Tool rounds add `tool` (running, then a final status) and `approval` events in between.
 */
export type StreamEvent =
  | { type: 'session'; sessionId: number }
  | { type: 'delta'; text: string }
  | { type: 'done'; sessionId: number; reply: string; createdAt: string }
  | { type: 'error'; sessionId?: number; reply?: string; detail: string }
  | {
      type: 'tool'
      sessionId: number
      callId: string
      name: string
      status: ToolStatus
      label: string | null
    }
  | ({ type: 'approval' } & PendingApproval)
  /** A piece of her voice (base64 PCM). These can keep coming after `done`. */
  | { type: 'audio'; data: string; sampleRate: number }
  /** She begins this sentence in so many milliseconds; with audio, just before its first piece. */
  | { type: 'saying'; text: string; inMs: number }
  | { type: 'speech_failed'; detail: string }

export type SessionSummary = {
  id: number
  channel: string
  startedAt: string
  lastActiveAt: string | null
  endedAt: string | null
  messageCount: number
  preview: string | null
}

export type SessionList = {
  items: SessionSummary[]
  total: number
  offset: number
  limit: number
  hasMore: boolean
}

export type SessionMessage = {
  id: number
  role: 'user' | 'assistant'
  content: string
  channel: string | null
  createdAt: string
}

export type SessionToolCall = {
  id: number
  tool: string
  arguments: { tool?: string; input?: Record<string, unknown> }
  status: string | null
  approvedBy: string | null
  output: string | null
  createdAt: string | null
}

export type SessionDetail = Omit<SessionSummary, 'messageCount' | 'preview'> & {
  summary: string | null
  messages: SessionMessage[]
  toolCalls: SessionToolCall[]
}

export type MemoryStatus = 'active' | 'superseded' | 'forgotten'

export type MemoryItem = {
  id: number
  content: string
  occurredAt: string | null
  createdAt: string | null
  lastRecalledAt: string | null
  salience: number | null
  status: MemoryStatus
  supersededBy: number | null
  source: string | null
  /** The conversation it came from ("why do you remember this?"). */
  conversationId: number | null
  relatedTable: string | null
  relatedId: number | null
  relatedName: string | null
}

export type MemoryOrder = 'weight' | 'newest'

export type MemoryListRequest = {
  search?: string
  status?: MemoryStatus
  order?: MemoryOrder
  offset?: number
  limit?: number
}

export type MemoryList = {
  items: MemoryItem[]
  total: number
  offset: number
  limit: number
  hasMore: boolean
}

export type SessionEnd = {
  sessionId: number
  ended: boolean
  summary: string | null
  remembered: number
}

/** What happened to THEA's permission at the provider when an account was disconnected. */
export type Revocation = 'revoked' | 'unconfirmed' | 'kept' | 'unsupported'

export type Integration = {
  name: string
  enabled: boolean
  /** `expired` means it was connected, but he has to sign in again. */
  status: 'connected' | 'not_configured' | 'expired' | (string & {})
  canConnect: boolean
}

export type HabitStatus = 'done' | 'skipped' | 'missed'

export type Habit = {
  id: number
  name: string
  category: string | null
  frequency: string | null
  /** Today is one of its days, whether or not it's done yet. */
  due: boolean
  today: HabitStatus | null
  streak: number
  best: number
  streakUnit: 'day' | 'week'
  done30: number
  /** The last two weeks, oldest first, ending today. Days are local dates (YYYY-MM-DD). */
  recent: { day: string; status: HabitStatus | null; due: boolean }[]
}

export type AgendaItem = {
  title: string
  /** A UTC instant, or a plain date for all-day events. */
  start: string
  end: string
  allDay: boolean
  location: string | null
}

export type ProjectTile = {
  platform: string
  name: string
  state: string
  health: 'ok' | 'problem' | 'idle'
  checkedAt: string
}

export type TaskState = 'open' | 'done' | 'removed'

export type Task = {
  id: number
  title: string
  notes: string | null
  project: string | null
  /** A local date (YYYY-MM-DD). */
  dueOn: string | null
  /** The days a daily task comes back on: daily, weekdays, weekends, or days like `mon, wed`. */
  repeats: string | null
  important: boolean
  minutes: number | null
  state: TaskState
  /** For today: due, overdue, or one of its days. */
  pressing: boolean
  late: boolean
  source: string
  sourceUrl: string | null
}

/** What can be set about a task; null clears it. */
export type TaskDetails = Partial<
  Pick<Task, 'title' | 'notes' | 'project' | 'dueOn' | 'repeats' | 'important' | 'minutes'>
>

export type TaskList = {
  today: string
  /** The most pressing first. */
  items: Task[]
  /** Daily ones that aren't for today. */
  resting: Task[]
  /** Today. */
  done: Task[]
}

export type FocusSession = {
  /** Still to do. */
  tasks: Task[]
  startedAt: string
  until: string | null
  /** What didn't belong, the newest first. */
  keptOut: { title: string; why: string; at: string }[]
  /** It ends when the time is up or the tasks are really done. */
  hardcore: boolean
  /** It can't be ended now. */
  locked: boolean
  /** The appointment that opened a hardcore one. */
  freeFor: string | null
}

export type Focus = {
  session: FocusSession | null
  /** Whether the browser extension is there to put tabs away. */
  browser: boolean
}

export type Reminder = { id: number; text: string; dueAt: string }

export type Today = {
  date: string
  timezone: string
  agenda: { state: 'ok' | 'not_connected' | 'unavailable'; items: AgendaItem[] }
  habits: Habit[]
  news: string[]
  /** Due today or overdue, until ticked off. */
  reminders: Reminder[]
  /** Still to do today, the most pressing first. */
  tasks: Task[]
}

export type Machine = {
  /** Percent. */
  cpu: number
  /** GB, like the disks. */
  memoryUsed: number
  memory: number
  disks: { name: string; free: number; size: number }[]
}

export type StatRange = '7d' | '30d' | '90d' | '365d'

export type StatSeries = {
  area: string
  name: string
  label: string
  unit: string | null
  how: 'average' | 'total' | 'latest'
  value: number
  previous: number | null
  /** null = no data that day. */
  points: { day: string; value: number | null }[]
}

export type LifeMoment = {
  /** task, focus, habit, talk, memory (a life event), phone, or the account it came from. */
  kind: string
  text: string
  /** Null: only the day is known. */
  at: string | null
  /** Of a focus session. */
  minutes: number | null
  conversationId: number | null
}

export type LifeNumber = { name: string; label: string; unit: string | null; value: number }

export type LifeDay = { day: string; moments: LifeMoment[]; numbers: LifeNumber[] }

/** Newest first; total and offset count days. */
export type LifeList = {
  items: LifeDay[]
  total: number
  offset: number
  limit: number
  hasMore: boolean
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
  }
}

const BASE_URL = process.env.NEXT_PUBLIC_THEA_API_URL ?? 'http://localhost:8000'

/** What the Action button's Shortcut calls (docs/api.md#the-action-button). */
export const ACTION_BUTTON_URL = `${BASE_URL}/api/v1/phone/talk`
const TOKEN_KEY = 'thea.api_token'

/** The personal API token is pasted once per device (pairing) and kept locally, never baked into the bundle. */
/** Fired on this tab when the token changes; other tabs get the browser's own `storage` event. */
export const TOKEN_EVENT = 'thea:token'

export const apiToken = {
  key: TOKEN_KEY,
  get: () => (typeof window === 'undefined' ? null : window.localStorage.getItem(TOKEN_KEY)),
  set: (token: string) => {
    window.localStorage.setItem(TOKEN_KEY, token.trim())
    window.dispatchEvent(new Event(TOKEN_EVENT))
  },
  clear: () => {
    window.localStorage.removeItem(TOKEN_KEY)
    window.dispatchEvent(new Event(TOKEN_EVENT))
  },
}

function headers(token: string | null = apiToken.get()): HeadersInit {
  return {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  }
}

async function errorFrom(response: Response): Promise<ApiError> {
  const data: unknown = await response.json().catch(() => null)
  // FastAPI errors look like {"detail": "..."}; show THEA's message, not "Request failed with 501".
  const detail = (data as { detail?: unknown } | null)?.detail
  if (response.status === 401)
    return new ApiError('This device isn’t paired. Add your token in Settings.', 401)
  return new ApiError(
    typeof detail === 'string' ? detail : 'Something went wrong talking to THEA.',
    response.status,
  )
}

async function request<T>(method: 'GET' | 'POST', path: string, body?: unknown): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    method,
    headers: headers(),
    body: body === undefined ? undefined : JSON.stringify(keysToSnake(body)),
  })
  if (!response.ok) throw await errorFrom(response)
  if (response.status === 204) return undefined as T
  return keysToCamel<T>(await response.json())
}

/** Parses a text/event-stream body into events. EventSource can't POST or send the bearer header. */
async function* readSse(response: Response): AsyncGenerator<StreamEvent> {
  const reader = response.body?.getReader()
  if (!reader) return
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let boundary = buffer.indexOf('\n\n')
    while (boundary !== -1) {
      const block = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      const data = block
        .split('\n')
        .filter((line) => line.startsWith('data: '))
        .map((line) => line.slice(6))
        .join('\n')
      if (data) yield keysToCamel<StreamEvent>(JSON.parse(data))
      boundary = buffer.indexOf('\n\n')
    }
  }
}

export type HomeDevice = {
  id: string
  name: string
  kind: string
  state: string
  on: boolean
  reachable: boolean
  /** Changing it opens or locks something, so it takes a second yes. */
  asks: boolean
  actions: string[]
  sensor: string | null
  unit: string | null
  brightnessPercent: number | null
  temperature: number | null
  targetTemperature: number | null
}

export type Home = {
  configured: boolean
  problem: string | null
  youAreIn: string | null
  rooms: { name: string; devices: HomeDevice[] }[]
  scenes: { id: string; name: string; asks: boolean }[]
}

export type HomeAct = {
  device: string
  action: string
  brightnessPercent?: number
  temperature?: number
  confirmed?: boolean
}

export type RoomListening = {
  on: boolean
  room: string | null
  listening: boolean
  problem: string | null
  /** Why most sentences need her name first. Null: she goes by Zach's voice. */
  needsName: 'setting' | 'call' | 'voice' | null
  /** The program that has the microphone. */
  call: string | null
}

/** Whether the room knows Zach's voice, or how much of it she has heard so far (seconds of `needed`). */
export type VoicePrint = {
  available: boolean
  known: boolean
  learning: boolean
  seconds: number
  needed: number
  problem: string | null
}

export type RecordField = {
  name: string
  /** `other` can't be filled in by hand. */
  type: 'text' | 'words' | 'number' | 'yes_no' | 'date' | 'other'
}
/** Field names are data here, so they stay as the agent spells them. */
export type RecordValue = { name: string; value: unknown }
export type RecordItem = { id: number; values: RecordValue[] }
export type RecordGroup = {
  kind: string
  /** There's one of these, like the profile. */
  single: boolean
  fields: RecordField[]
  items: RecordItem[]
}

export type Mode = 'active' | 'private' | 'asleep' | 'off'
export type ModeState = { mode: Mode; since: string | null; recording: boolean }

export type DetailedHealth = Health & {
  dependencies: { name: string; ok: boolean; detail: string | null }[]
}

/** One name that sets the lights, the music, the windows and how she is, all at once. */
export type Protocol = { name: string; steps: string[]; mood: string; quiet: boolean }
export type Protocols = { active: string | null; items: Protocol[] }

/** How her remarks were taken. `willing`: how often she still makes one like it, 0 to 1. */
export type Learned = {
  remarks: { kind: string; answered: number; ignored: number; willing: number }[]
  wrong: number
  missed: number
  /** Running ones that landed. */
  jokes: string[]
}
export type Attention = {
  nameOnly: boolean
  bookends: boolean
  prepares: boolean
  offers: boolean
  catchUp: boolean
  routines: boolean
  finds: boolean
  looks: boolean
}

/** Her camera in the room (ADR 0035). */
export type EyesState = {
  on: boolean
  watching: boolean
  problem: string | null
  present: boolean
  company: boolean
  seen: { at: string; text: string }[]
}

export type Preference = { id: number; text: string }

/** Words that stand for a request. One of them can be the phone's Action button. */
export type Phrase = { id: number; phrase: string; request: string; onButton: boolean }

export type Timing = { name: string; ms: number }
/** `stages` count from the start of the turn; each tool has its own length. */
export type TurnTiming = { at: string; channel: string; stages: Timing[]; tools: Timing[] }

export type TranscriptState = {
  running: boolean
  startedAt: string | null
  items: { name: string; savedAt: string }[]
}

export type MemoryDraft = { content: string; salience?: number }

export const theaApi = {
  health: () => request<Health>('GET', '/health'),
  healthDetailed: () => request<DetailedHealth>('GET', '/health/detailed'),
  timings: () => request<{ items: TurnTiming[] }>('GET', '/api/v1/timings'),

  mode: () => request<ModeState>('GET', '/api/v1/mode'),
  setMode: (mode: Mode) => request<ModeState>('POST', '/api/v1/mode', { mode }),

  /** The morning brief's time, "07:30", or null for none. */
  brief: () => request<{ at: string | null }>('GET', '/api/v1/brief'),
  setBrief: (at: string | null) => request<{ at: string | null }>('POST', '/api/v1/brief', { at }),

  /** Whether she may say something unasked about what's on the PC. */
  remarks: () => request<{ on: boolean }>('GET', '/api/v1/remarks'),
  setRemarks: (on: boolean) => request<{ on: boolean }>('POST', '/api/v1/remarks', { on }),

  /** Relaxed: she only asks about what can't be undone or reaches other people. */
  permissions: () => request<{ relaxed: boolean }>('GET', '/api/v1/permissions'),
  setPermissions: (relaxed: boolean) =>
    request<{ relaxed: boolean }>('POST', '/api/v1/permissions', { relaxed }),

  protocols: () => request<Protocols>('GET', '/api/v1/protocols'),
  /** Without a name it ends the one that's on. */
  runProtocol: (name: string | null) =>
    request<{ said: string }>('POST', '/api/v1/protocols/run', { name }),
  /** Not now, to the one she's offering. */
  declineProtocol: () => request<{ deleted: boolean }>('POST', '/api/v1/protocols/decline'),
  deleteProtocol: (name: string) =>
    request<{ deleted: boolean }>(
      'POST',
      `/api/v1/protocols/delete?name=${encodeURIComponent(name)}`,
    ),

  jobs: () => request<{ items: Job[] }>('GET', '/api/v1/jobs'),
  stopJob: (id: string) => request<Job>('POST', `/api/v1/jobs/stop?id=${encodeURIComponent(id)}`),
  continueJob: (id: string) =>
    request<Job>('POST', `/api/v1/jobs/continue?id=${encodeURIComponent(id)}`),

  /** Spreads out everything on something over the hologram. Null: what there is to choose from. */
  openWorkshop: (topic: string | null) =>
    request<WorkshopView>('POST', '/api/v1/workshop/open', { topic }),
  /** Opens a file or page that's in the workshop, on the PC. */
  launch: (opens: string) =>
    request<{ opened: boolean }>('POST', '/api/v1/workshop/launch', { opens }),

  learned: () => request<Learned>('GET', '/api/v1/learned'),
  forgetLearned: () => request<{ deleted: boolean }>('POST', '/api/v1/learned/forget'),
  attention: () => request<Attention>('GET', '/api/v1/attention'),
  setAttention: (to: Attention) => request<Attention>('POST', '/api/v1/attention', to),

  eyes: () => request<EyesState>('GET', '/api/v1/eyes'),
  setEyes: (on: boolean) => request<EyesState>('POST', '/api/v1/eyes', { on }),
  /** Hand control needs the webcam, or is done with it. */
  lendEyes: (on: boolean) => request<EyesState>('POST', '/api/v1/eyes/hands', { on }),
  forgetSeen: () => request<{ deleted: boolean }>('POST', '/api/v1/eyes/forget'),

  records: () => request<{ groups: RecordGroup[] }>('POST', '/api/v1/records/list', {}),
  /** Adds one, or changes the given fields of an existing one. */
  saveRecord: (body: { kind: string; id?: number; fields: Record<string, unknown> }) =>
    request<{ id: number }>('POST', '/api/v1/records/save', body),
  deleteRecord: (body: { kind: string; id: number }) =>
    request<void>('POST', '/api/v1/records/delete', body),

  /** How she should be, in the order it was asked for. */
  preferences: () => request<{ items: Preference[] }>('GET', '/api/v1/preferences'),
  addPreference: (text: string) => request<Preference>('POST', '/api/v1/preferences', { text }),
  deletePreference: (id: number) =>
    request<{ deleted: boolean }>(
      'POST',
      `/api/v1/preferences/delete?id=${encodeURIComponent(id)}`,
    ),

  phrases: () => request<{ items: Phrase[] }>('GET', '/api/v1/phrases'),
  /** The same words again replace what they stood for. */
  addPhrase: (body: Omit<Phrase, 'id'>) => request<Phrase>('POST', '/api/v1/phrases', body),
  deletePhrase: (id: number) =>
    request<{ deleted: boolean }>('POST', `/api/v1/phrases/delete?id=${encodeURIComponent(id)}`),

  transcripts: () => request<TranscriptState>('GET', '/api/v1/transcripts'),
  startTranscript: () => request<TranscriptState>('POST', '/api/v1/transcripts/start'),
  /** Takes as long as the summary does. `name` is null when nobody said anything. */
  stopTranscript: () =>
    request<{ name: string | null; summary: string | null }>('POST', '/api/v1/transcripts/stop'),
  transcript: (name: string) =>
    request<{ name: string; text: string }>(
      'GET',
      `/api/v1/transcripts/text?name=${encodeURIComponent(name)}`,
    ),

  chat: (body: ChatRequest) =>
    request<ChatResponse>('POST', '/api/v1/chat', { channel: 'web', ...body }),

  async *chatStream(body: ChatRequest, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
    const response = await fetch(`${BASE_URL}/api/v1/chat/stream`, {
      method: 'POST',
      headers: headers(),
      body: JSON.stringify(keysToSnake({ channel: 'web', ...body })),
      signal,
    })
    if (!response.ok) throw await errorFrom(response)
    yield* readSse(response)
  },

  /** What was said in a recording; empty when nobody spoke. */
  async transcribe(recording: Blob): Promise<{ text: string; addressed: number }> {
    const response = await fetch(`${BASE_URL}/api/v1/voice/transcribe`, {
      method: 'POST',
      headers: { ...headers(), 'Content-Type': recording.type || 'application/octet-stream' },
      body: recording,
    })
    if (!response.ok) throw await errorFrom(response)
    return keysToCamel<{ text: string; addressed: number }>(await response.json())
  },

  /** Has the room listen, as if someone had said her name. Fails when no room is listening. */
  wakeRoom: () => request<void>('POST', '/api/v1/voice/wake'),

  /** Everything that happens with her, as it happens. Connects again by itself until closed. */
  live(onEvent: (event: LiveEvent) => void, onLost: () => void): () => void {
    let socket: WebSocket | null = null
    let retry: ReturnType<typeof setTimeout> | undefined
    let closed = false
    let wait = LIVE_RETRY_MS
    const connect = () => {
      const ws = (socket = new WebSocket(`${BASE_URL.replace(/^http/, 'ws')}/api/v1/ws`))
      ws.onopen = () =>
        ws.send(JSON.stringify({ type: 'auth', token: apiToken.get(), hologram: inHologram() }))
      ws.onmessage = (message) => {
        const frame = keysToCamel<{ type: string; event: LiveEvent }>(JSON.parse(message.data))
        if (frame.type === 'ready') wait = LIVE_RETRY_MS
        if (frame.type === 'live') onEvent(frame.event)
      }
      ws.onclose = () => {
        if (closed) return
        onLost()
        retry = setTimeout(connect, wait)
        wait = Math.min(wait * 2, 30_000)
      }
    }
    connect()
    return () => {
      closed = true
      clearTimeout(retry)
      socket?.close()
    }
  },

  home: () => request<Home>('GET', '/api/v1/home'),
  /** Does it, and answers with the house as it is now. */
  homeAct: (body: HomeAct) => request<Home>('POST', '/api/v1/home/act', body),

  /** The switch for "Hey THEA", and whether a room microphone is really open behind it. */
  listening: () => request<RoomListening>('GET', '/api/v1/voice/status'),
  setListening: (on: boolean) =>
    request<{ on: boolean }>('POST', '/api/v1/voice/listening', { on }),
  voicePrint: () => request<VoicePrint>('GET', '/api/v1/voice/print'),
  setVoicePrint: (what: 'learn' | 'cancel' | 'forget') =>
    request<VoicePrint>('POST', '/api/v1/voice/print', { do: what }),

  listSessions: (offset = 0, limit = 50) =>
    request<SessionList>('POST', '/api/v1/sessions/list', { offset, limit }),
  session: (id: number) =>
    request<SessionDetail>('GET', `/api/v1/session?id=${encodeURIComponent(id)}`),

  endSession: (sessionId?: number) =>
    request<SessionEnd>(
      'POST',
      '/api/v1/sessions/end',
      sessionId === undefined ? {} : { sessionId },
    ),

  listMemories: (body: MemoryListRequest) =>
    request<MemoryList>('POST', '/api/v1/memories/list', body),
  /** Something she already knows comes back as it was. */
  addMemory: (body: MemoryDraft) => request<MemoryItem>('POST', '/api/v1/memories', body),
  /** Answers with the new memory that takes the old one's place. */
  correctMemory: (id: number, body: MemoryDraft) =>
    request<MemoryItem>('POST', `/api/v1/memories/update?id=${encodeURIComponent(id)}`, body),
  forgetMemory: (id: number) =>
    request<MemoryItem>('POST', `/api/v1/memories/forget?id=${encodeURIComponent(id)}`),
  deleteMemory: (id: number) =>
    request<{ deleted: boolean }>('POST', `/api/v1/memories/delete?id=${encodeURIComponent(id)}`),

  pendingApprovals: () => request<{ items: PendingApproval[] }>('GET', '/api/v1/approvals/pending'),
  resolveApproval: (approvalId: string, approved: boolean) =>
    request<{ approvalId: string; decision: string }>('POST', '/api/v1/approvals/resolve', {
      approvalId,
      approved,
    }),
  /** Words typed or said while something waits. No answer: they weren't a yes or no. */
  answerApproval: (text: string) =>
    request<{ answer: string | null; say: string | null }>('POST', '/api/v1/approvals/answer', {
      text,
    }),
  /** Emergency stop: ends whatever she's doing at the next step and declines anything waiting. */
  stop: () => request<{ stopped: boolean; approvalsCancelled: number }>('POST', '/api/v1/stop'),

  integrations: () => request<{ items: Integration[] }>('GET', '/api/v1/integrations'),
  /** Starts a sign-in; send the browser to the returned page. */
  connectAccount: (name: string) =>
    request<{ authorizeUrl: string }>('POST', '/api/v1/integrations/connect', { name }),
  finishSignIn: (provider: string, state: string, code?: string) =>
    request<Integration>('POST', '/api/v1/integrations/finish', { provider, state, code }),
  disconnectAccount: (name: string) =>
    request<{ disconnected: boolean; revocation: Revocation }>(
      'POST',
      '/api/v1/integrations/disconnect',
      { name },
    ),

  today: () => request<Today>('GET', '/api/v1/today'),
  /** How the computer she runs on is doing. Takes a second. */
  machine: () => request<Machine>('GET', '/api/v1/machine'),
  projects: () => request<{ items: ProjectTile[] }>('GET', '/api/v1/projects'),
  finishReminder: (id: number) =>
    request<{ done: boolean }>('POST', `/api/v1/reminders/done?id=${encodeURIComponent(id)}`),
  tasks: () => request<TaskList>('POST', '/api/v1/tasks/list', {}),
  createTask: (task: TaskDetails & { title: string }) =>
    request<Task>('POST', '/api/v1/tasks/create', task),
  updateTask: (id: number, change: TaskDetails) =>
    request<Task>('POST', '/api/v1/tasks/update', { id, ...change }),
  settleTask: (id: number, state: TaskState) =>
    request<Task>('POST', '/api/v1/tasks/settle', { id, state }),
  focus: () => request<Focus>('GET', '/api/v1/focus'),
  startFocus: (taskIds: number[], minutes: number | null, hardcore = false) =>
    request<Focus>('POST', '/api/v1/focus/start', { taskIds, minutes, hardcore }),
  endFocus: () => request<Focus>('POST', '/api/v1/focus/end'),
  /** What was put away last belongs after all. */
  allowFocus: () => request<Focus>('POST', '/api/v1/focus/allow', {}),
  habits: () =>
    request<{ items: Habit[]; total: number }>('POST', '/api/v1/habits/list', { limit: 200 }),
  createHabit: (name: string, frequency: string) =>
    request<Habit>('POST', '/api/v1/habits/create', { name, frequency }),
  /** `clear` undoes the day's entry. `day` defaults to today; up to a week back. */
  logHabit: (habitId: number, status: HabitStatus | 'clear', day?: string) =>
    request<Habit>('POST', '/api/v1/habits/log', { habitId, status, day }),
  archiveHabit: (id: number) =>
    request<{ archived: boolean }>('POST', `/api/v1/habits/archive?id=${encodeURIComponent(id)}`),
  stats: (range: StatRange) =>
    request<{ rangeDays: number; items: StatSeries[] }>(
      'GET',
      `/api/v1/stats/summary?range=${range}`,
    ),
  lifeLog: (body: { search?: string; offset?: number; limit?: number }) =>
    request<LifeList>('POST', '/api/v1/life/list', body),

  /** Null when the server has no notification keys. */
  pushKey: () => request<{ publicKey: string | null }>('GET', '/api/v1/push/key'),
  pushSubscribe: (body: {
    endpoint: string
    keys: { p256dh: string; auth: string }
    device: string
  }) => request<{ done: boolean }>('POST', '/api/v1/push/subscribe', body),
  pushUnsubscribe: (endpoint: string) =>
    request<{ done: boolean }>('POST', '/api/v1/push/unsubscribe', { endpoint }),
  pushTest: () => request<{ sent: number }>('POST', '/api/v1/push/test'),

  /** The conversation a reloaded client should resume, or null when there isn't one. */
  async currentSession(): Promise<SessionDetail | null> {
    try {
      return await request<SessionDetail>('GET', '/api/v1/session')
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null
      throw err
    }
  },

  /** Checks a token before saving it, so pairing fails loudly instead of later. */
  async verifyToken(token: string): Promise<boolean> {
    const response = await fetch(`${BASE_URL}/api/v1/sessions/list`, {
      method: 'POST',
      headers: headers(token.trim()),
      body: JSON.stringify({ offset: 0, limit: 1 }),
    })
    if (response.status === 401) return false
    if (!response.ok) throw await errorFrom(response)
    return true
  },
}
