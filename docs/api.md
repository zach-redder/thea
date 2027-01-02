# API

The agent (`services/agent`, port 8000) is the single API every client uses:
the web app, the phone, the desktop app, and the other THEA services. FastAPI
serves interactive docs at **`http://<host>:8000/docs`**.

> **Status:** health (with real Postgres/Redis probes), chat, streaming chat,
> sessions and the WebSocket chat work (Phase 1). Every other `/api/v1/*` route
> exists with its final request schema and auth, and returns `501` until its
> phase is built.

## Conventions

- **JSON is snake_case.** The web client converts to and from camelCase at the
  boundary (`apps/web/lib/case-convert.ts`).
- **Timestamps are UTC ISO 8601** (`2026-11-05T14:30:00Z`). Clients format them
  for display.
- **Reads are `GET` and writes or actions are `POST`.** IDs go in query
  parameters (`GET /api/v1/session?id=...`), not path segments. Lists are
  `POST .../list` with `offset`, `limit` and filters in the body.
- **Errors** look like `{"detail": "human-readable message"}`. Show `detail`
  to the user, not the HTTP status text.

## Authentication

Every route except `/health*` needs:

```
Authorization: Bearer <THEA_API_TOKEN>
```

- If no token is configured on the server, protected routes return **503**.
  They never fall open.
- A wrong or missing token returns **401**.
- Browsers can't set headers on a WebSocket, so `/api/v1/ws` expects the
  token as its **first message**.

See [security.md](security.md).

## Endpoints

### Health (public)

| Method | Path | Returns |
|---|---|---|
| GET | `/health` | `{status, service, version}`, used for liveness and Docker healthchecks |
| GET | `/health/detailed` | Plus `dependencies: [{name, ok, detail}]` for Postgres, Redis, voice, home |

### Conversation

| Method | Path | Body / query | Purpose |
|---|---|---|---|
| POST | `/api/v1/chat` | `{message, session_id?, channel?, room?, speak?}` | Send a message and get the full reply: `{session_id, reply, created_at, degraded}` |
| POST | `/api/v1/chat/stream` | same | Same, but the reply streams back as Server-Sent Events |
| POST | `/api/v1/voice/transcribe` | the recording itself (WebM or MP4, up to 10 MB) | `{text}`; empty when nobody spoke |
| GET | `/api/v1/voice/print` | | `{available, known, learning, seconds, needed, problem}`: whether the room knows Zach's voice |
| POST | `/api/v1/voice/print` | `{do: "learn" \| "cancel" \| "forget"}` | The same, afterwards. 409 when the room isn't listening |
| WS | `/api/v1/ws` | first message `{"type":"auth","token":"..."}`; `"hologram": true` in it says views can be shown there | Live channel: streamed replies now; push-to-talk audio, approvals, proactive pushes later |

- `session_id` is an integer. Leave it out to continue the current
  conversation: the most recent one active within the last 2 hours, from any
  device. That's how a conversation moves from the web app to the phone.
- `degraded: true` means `reply` is THEA's plain fallback (the model was
  unreachable or declined), not a real answer. It's still safe to show.
- **Streamed turns** (SSE `event: <type>` + `data: <json>`, and WebSocket
  frames with the same JSON): `session {session_id}`, then `delta {text}`
  repeated, then `done {session_id, reply, created_at}` or
  `error {session_id?, reply?, detail}`. On `error`, show `reply` when present.
- **Spoken replies (SSE only):** with `speak: true` the stream also carries
  `audio {data, sample_rate}`: base64 of raw 16-bit little-endian mono samples,
  to be played in order. Audio can keep arriving after `done`; the stream
  closes when there's no more. `saying {text, in_ms}`
  comes just before a sentence is heard. `speech_failed {detail}` means the rest won't be
  voiced; the written reply isn't affected.
- **WebSocket:** after auth the server sends `{"type":"ready"}`. Send
  `{"type":"chat", message, session_id?, channel?}` frames; turns run one at a
  time per socket. Unknown frames get an `error` frame and the socket stays open.

`channel` is one of `web`, `phone`, `desktop` and tells THEA how to answer.
For example, phone replies are shorter. `voice` is for messages that were
spoken: replies are one or two sentences, written for the ear.

### The desktop app

`WebSocket /api/v1/browser`: the same handshake, for the browser extension. Messages: `thea_contracts/browser.py`
([focus.md](focus.md#the-browser-extension)).

`WebSocket /api/v1/desktop`: `{"type":"auth","token"}` → `{"type":"ready"}`, then
messages from `thea_contracts.desktop`. The app sends `desktop_hello` (what it can
do; send it again to change that) and gets `{"type":"attached"}`. The agent sends
`desktop_request`, `desktop_cancel` and `desktop_note`; the app answers with
`desktop_result`, and `desktop_report` when a coding session ends. The newest app
connected is the one that's used.

### Sessions and memory (dashboard)

| Method | Path | Body / query | Purpose |
|---|---|---|---|
| POST | `/api/v1/sessions/list` | `{search?, offset, limit}` | Recent conversations |
| GET | `/api/v1/session` | `?id=` (optional) | One conversation with its messages. Without `id`: the current conversation, or 404 if there isn't one (what a reloaded client resumes) |
| POST | `/api/v1/sessions/end` | `{session_id?}` | Close a conversation now and distill its memories → `{session_id, ended, summary, remembered}`. 404 if none is open; 503 if the model is unreachable (it stays open and the idle sweep retries) |
| POST | `/api/v1/memories/list` | `{search?, status?, order?, offset, limit}` | Browse `thea.memories`, newest first, or with `order: "weight"` what matters most first. `search` is a literal, case-insensitive substring; `status` is `active`, `superseded` or `forgotten` (default all). Each item carries `conversation_id` (provenance: "why do you remember this?") and `related_name` |
| POST | `/api/v1/memories` | `{content, salience?}` | Add one by hand → the item. Something she already knows comes back as it was |
| POST | `/api/v1/memories/update` | `?id=`, `{content, salience?}` | Correct one → the new item; the old wording stays as `superseded` |
| POST | `/api/v1/memories/forget` | `?id=` | Stop using a memory: status `forgotten`, vector cleared, row kept so the log still explains itself → the item |
| POST | `/api/v1/memories/delete` | `?id=` | Erase a memory entirely → `{deleted: true}` |

### Modes, phrases, transcripts, timings

See [modes-and-commands.md](modes-and-commands.md).

| Method | Path | Body / query | Purpose |
|---|---|---|---|
| GET | `/api/v1/mode` | n/a | `{mode, since, recording}`; `mode` is `active`, `private`, `asleep` or `off`; `recording` means a transcript is running |
| POST | `/api/v1/mode` | `{mode}` | Switch → the same |
| GET, POST | `/api/v1/brief` | `{at}` | When the morning brief arrives, `"07:30"` on his clock, or null for none |
| GET, POST | `/api/v1/remarks` | `{on}` | Whether she speaks up by herself: remarks, nudges and the hello at sign-in |
| GET, POST | `/api/v1/eyes` | `{on}` | The camera in the room: switched on, watching now, a problem, who's in view (nobody, him, company), and what she wrote down |
| POST | `/api/v1/eyes/hands` | `{on}` | Hand control needs the webcam (repeated every 30 s) or is done with it |
| POST | `/api/v1/eyes/forget` | | Deletes what she wrote down |
| GET, POST | `/api/v1/attention` | `{name_only, bookends, prepares, offers, catch_up, routines, looks, finds}` | Whether she waits for her name in a room, starts and ends the day with a word, gets things ready unasked, offers protocols, says what was missed, asks about routines, looks at the window in front, and puts tasks she finds on the list |
| GET | `/api/v1/learned` | n/a | `{remarks: [{kind, answered, ignored, willing}], wrong, missed, jokes}`, from the last 90 days; `jokes` are the running ones |
| POST | `/api/v1/learned/forget` | n/a | Start over, jokes included |
| GET | `/api/v1/protocols` | n/a | `{active, items: [{name, steps, mood, quiet}]}` |
| POST | `/api/v1/protocols/run` | `{name}` | Start that one, or with null end the one that's on → `{said}` |
| POST | `/api/v1/protocols/decline` | n/a | Not now, to the one she's offering → `{deleted}` |
| POST | `/api/v1/protocols/delete` | `?name=` | Remove one |
| GET | `/api/v1/jobs` | n/a | Background jobs, oldest first: `{items: [{id, title, state, steps, done, now, notes, report, told, tell_at, started_at, ended_at}]}` |
| POST | `/api/v1/jobs/stop`, `/api/v1/jobs/continue` | `?id=` | Pause one, or go on from where it was. 404 and 409 when that isn't possible |
| POST | `/api/v1/workshop/open` | `{topic}` | Spread out everything on it over the hologram; null shows the choice. 404 when there's nothing, or no hologram |
| POST | `/api/v1/workshop/launch` | `{opens}` | Open a file or page that's in the workshop now |
| GET, POST | `/api/v1/permissions` | `{relaxed}` | How much she asks ([ADR 0025](decisions/0025-relaxed-and-a-spoken-yes.md)); the `desktop_control` row's `requires_confirm`, turned around |
| GET | `/api/v1/preferences` | n/a | How she should be: `{items: [{id, text}]}`, in the order asked |
| POST | `/api/v1/preferences` | `{text}` | Add one, at most 200 characters; 422 says what's wrong |
| POST | `/api/v1/preferences/delete` | `?id=` | Drop one |
| GET | `/api/v1/phrases` | n/a | `{items: [{id, phrase, request, on_button}]}` |
| POST | `/api/v1/phrases` | `{phrase, request, on_button?}` | Add one; the same words again replace it |
| POST | `/api/v1/phrases/delete` | `?id=` | Remove one |
| POST | `/api/v1/records/list` | `{}` | Everything on record about Zach: `{groups: [{kind, single, fields: [{name, type}], items: [{id, values: [{name, value}]}]}]}` |
| POST | `/api/v1/records/save` | `{kind, id?, fields}` | Add one, or change the given fields → `{id}`; 422 says what's wrong |
| POST | `/api/v1/records/delete` | `{kind, id}` | Remove one → 204; routines and rooms can't be, other things hang on them |
| GET | `/api/v1/transcripts` | n/a | `{running, started_at, items: [{name, saved_at}]}` |
| POST | `/api/v1/transcripts/start` | n/a | 409 when one is running, the microphones are off, or in private mode |
| POST | `/api/v1/transcripts/stop` | n/a | Write the summary and save → `{name, summary}`; `name` is null when nobody spoke |
| GET | `/api/v1/transcripts/text` | `?name=` | One saved file |
| GET | `/api/v1/timings` | n/a | The last 50 turns: `{items: [{at, channel, stages, tools}]}`, in ms, never words |

### Approvals

| Method | Path | Body | Purpose |
|---|---|---|---|
| POST | `/api/v1/approvals/resolve` | `{approval_id, approved}` | Approve or deny a pending tool call that needs confirmation |
| POST | `/api/v1/approvals/answer` | `{text}` | Words said or typed while something waits → `{answer, say}`; `answer` is null when they weren't a yes or no |

Pending approvals are pushed over the WebSocket, and appear as a push
notification on the phone once that's built.

### Connected accounts

| Method | Path | Body | Purpose |
|---|---|---|---|
| GET | `/api/v1/integrations` | — | `{items: [{name, enabled, status, can_connect}]}`; `status` is `connected`, `not_configured` or `expired` |
| POST | `/api/v1/integrations/connect` | `{name}` | Start a sign-in for a `thea.integrations` name → `{authorize_url}`. 409 if it's switched off, has no sign-in, or lacks a setting (named in the message) |
| POST | `/api/v1/integrations/finish` | `{provider, state, code}` | Finish it with what the provider sent back to `WEB_BASE_URL/settings/<provider>` (Plaid sends no `code`). 400 if it expired, was used, or a permission wasn't granted |
| POST | `/api/v1/integrations/disconnect` | `{name}` | Delete the tokens, and revoke them where possible → `{disconnected, revocation}`: `revoked`, `unconfirmed`, `kept` (another connected account shares the permission) or `unsupported` |

### Phone, stats and control

| Method | Path | Body / query | Purpose |
|---|---|---|---|
| POST | `/api/v1/phone/context` | `PhoneContext` (place, movement, battery, focus mode, now playing) | The phone pushes context on events (arriving home, focus changed). Only the fields sent change; null clears one. `{kept: false}` while privacy mode is on |
| POST | `/api/v1/phone/action` | `{message?}` | Do `message`, or without one the phrase chosen for the Action button → `{reply}` within 25 seconds, written to be spoken. What takes longer or needs an okay follows as a notification. 409 without a message or a chosen phrase |
| POST | `/api/v1/phone/talk` | `{message?}` | The same, answered as a sound file (`audio/wav`) in her own voice. If she can't speak: an error, and the reply as a notification |
| POST | `/api/v1/phone/share` | `{kind, content, title?}` | Share sheet -> "remember this". `kind`: link, note or text, up to 400 characters. 409 while privacy mode is on |
| POST | `/api/v1/metrics/log` | `{samples: [{area, name, value, day?}]}` | Health numbers, one per local day; sending a day again replaces it |
| GET | `/api/v1/projects` | — | Vercel, Supabase and Render projects as of the last sync: `{items: [{platform, name, state, health, checked_at}]}` |
| POST | `/api/v1/reminders/done?id=` | — | Tick off a reminder or cancel a timer → `{done}`; false if it wasn't open. THEA sets them; `/today` lists them |
| GET | `/api/v1/push/key` | — | `{public_key}` a browser needs to turn notifications on; null without VAPID keys |
| POST | `/api/v1/push/subscribe` | `{endpoint, keys: {p256dh, auth}, device?}` | Notify this device. Only the browser vendors' push services are accepted |
| POST | `/api/v1/push/unsubscribe` | `{endpoint}` | Stop |
| POST | `/api/v1/push/test` | — | Send a test → `{sent}`, how many devices took it |
| GET | `/api/v1/today` | — | Agenda, tasks and habits due, news from connected accounts |
| POST | `/api/v1/tasks/list` | `{search?}` | Open tasks, the most pressing first; daily ones that rest today; what got done today |
| POST | `/api/v1/tasks/create` | `{title, due_on?, repeats?, notes?, project?, important?, minutes?}` | Add a task. `repeats`: daily, weekdays, weekends or days like `mon, wed` |
| POST | `/api/v1/tasks/update` | `{id, ...}` | Change what's sent; `null` clears it |
| POST | `/api/v1/tasks/settle` | `{id, state}` | `done`, `open` (put back) or `removed` |
| GET | `/api/v1/focus` | — | The focus session that's on, or `session: null`; `browser`: whether an extension is connected |
| POST | `/api/v1/focus/start` | `{task_ids, minutes?, hardcore?}` | Start one on up to five open tasks; replaces the one that's on, unless that is a hardcore one (409) |
| POST | `/api/v1/focus/end` | — | End it; 409 while a hardcore one is locked |
| POST | `/api/v1/focus/allow` | `{whole_site?}` | What was put away last belongs after all |
| GET | `/api/v1/stats/summary` | `?range=7d` | Every measure with data (`7d`, `30d`, `90d`, `365d`), with the period before for comparison |
| GET | `/api/v1/machine` | — | The computer she runs on: processor, memory, disks |
| GET | `/api/v1/stats/series` | `?area=sleep&range=30d` | One area: sleep, activity, body, habits, calendar, github or thea |
| POST | `/api/v1/habits/list` | `{search?, offset, limit}` | Habits with streaks and today's status |
| POST | `/api/v1/habits/create` | `{name, frequency, category?}` | Start a habit. `frequency`: daily, weekdays, weekends, weekly, 3 times a week, days like `mon, wed, fri`, or anytime |
| POST | `/api/v1/habits/log` | `{habit_id, status, day?, notes?}` | `done`, `skipped` (excused), `missed` or `clear` (undo); today or the last week |
| POST | `/api/v1/habits/archive` | `?id=` | Stop tracking it; its history stays |
| POST | `/api/v1/life/list` | `{search?, offset, limit}` | Days, newest first: what he finished, focused on, kept up and talked about, and the day's numbers. `offset` and `limit` count days |
| POST | `/api/v1/stop` | — | Emergency stop: cancel in-flight turns and queued actions |

Design: [stats-and-dashboard.md](stats-and-dashboard.md), [integrations.md](integrations.md#phone).

### Service-to-service

| Method | Path | Called by | Body |
|---|---|---|---|
| GET | `/api/v1/voice/room` (agent) | voice | `RoomSettings`: listening, asleep, phrases, whether a transcript runs |
| POST | `/api/v1/transcripts/lines` (agent) | voice | `TranscriptLine`, one sentence; ignored unless a transcript runs |
| POST | `/api/v1/eyes` (vision) | agent | `EyesCommand` → `EyesStatus`: watch or don't. Repeated, or the camera goes off after 150 s |
| POST | `/api/v1/look` (vision) | agent | `Still`, or 409 unless exactly one person is there |
| POST | `/api/v1/triggers` (agent) | voice, vision | `VoiceUtterance`, `VisionEvent` or `PhoneContext` |
| POST | `/api/v1/synthesize` (voice, :8010) | agent | `SynthesizeCommand` → streamed PCM |
| POST | `/api/v1/transcribe` (voice, :8010) | agent | a recording → `Transcript` |
| GET, POST | `/api/v1/voiceprint` (voice, :8010) | agent | `VoicePrintCommand` → `VoicePrint` |
| POST | `/api/v1/speak` (voice, :8010) | agent | `SpeakCommand` (501 until there are room speakers) |
| POST | `/api/v1/commands` (home, :8030) | agent | `DeviceCommand` |

These bodies are defined once, in `packages/thea-contracts`, and use the same
bearer token.

## Examples

```bash
TOKEN=...   # from your .env

curl http://localhost:8000/health

curl -X POST http://localhost:8000/api/v1/chat \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"message": "What is on my calendar tomorrow?", "channel": "phone"}'
```

### iOS Shortcut ("Hey Siri, ask THEA")

1. **Dictate Text** → store as `Message`.
2. **Get Contents of URL**:
   - URL `https://<server>.<tailnet>.ts.net:8443/api/v1/chat`
   - method POST
   - headers `Authorization: Bearer <token>`, `Content-Type: application/json`
   - JSON body `{"message": Message, "channel": "phone"}`
3. **Get Dictionary Value** `reply` → **Speak Text**.

### The Action button

Press, say it, and she does it and answers out loud. Make a Shortcut
(Settings, "iPhone Action button" in the web app copies the address and key):

1. **Dictate Text**, stop listening after a pause.
2. **Get Contents of URL**: POST to `https://<server>.<tailnet>.ts.net:8443/api/v1/phone/talk`,
   header `Authorization: Bearer <token>`, JSON body with a text field `message` =
   Dictated Text.
3. **Play Sound**, with Contents of URL as its input.

That's her ElevenLabs voice, and each answer uses its credits. For Apple's voice
and no credits, POST to `/api/v1/phone/action` instead, then **Get Dictionary
Value** `reply` and **Speak Text**.

Then pick it on the phone under Settings, Action Button, Shortcut (iPhone 15 Pro
or later; otherwise Accessibility, Touch, Back Tap). It also works as "Hey Siri,"
plus the Shortcut's name.

The reply comes within 25 seconds. If the work takes longer, or needs an okay,
she says so and the result follows as a notification. Sending `{}` instead does
the phrase marked "Put on the Action button" in Settings, for a second, silent
Shortcut.

- **Android:** the same request from Tasker or MacroDroid, on a widget or the
  side key.

### iOS automations: what the phone tells her

Each is a Shortcuts **Automation** with one **Get Contents of URL** action:
POST, the same two headers as above, and a JSON body. Turn off "Ask Before
Running". Send only the fields that changed.

| When (Automation trigger) | URL | JSON body |
|---|---|---|
| Arrive at a place | `/api/v1/phone/context` | `{"place": "home", "movement": "arriving"}` |
| Leave a place | `/api/v1/phone/context` | `{"place": "home", "movement": "leaving"}` |
| A Focus turns on | `/api/v1/phone/context` | `{"focus_mode": "work"}` |
| A Focus turns off | `/api/v1/phone/context` | `{"focus_mode": null}` |
| Battery falls below 20% | `/api/v1/phone/context` | `{"battery_percent": 20, "charging": false}` |
| Charger connected | `/api/v1/phone/context` | `{"charging": true}` |

Places are names you pick; coordinates are never sent. Shortcuts can't enter
`null` in a dictionary: use a **Text** action with the JSON and send it as the
request body (File).

### iOS Shortcut: health numbers every morning

A **Time of Day** automation. For each number, **Find Health Samples** (or
**Calculate Statistics** for a sum), then one POST to `/api/v1/metrics/log`:

```json
{"samples": [
  {"area": "sleep", "name": "hours", "value": 7.4},
  {"area": "activity", "name": "steps", "value": 8200, "day": "2026-12-23"}
]}
```

`day` defaults to today; a night's sleep belongs to the day you woke up, and
yesterday's steps need yesterday's date. Accepted: `sleep/hours`,
`activity/steps`, `activity/exercise_minutes`, `body/weight` (any unit, always
the same one) and `body/resting_heart_rate`. With a Garmin watch connected, only
weight is worth sending: the watch fills in the rest every hour.

### iOS Shortcut: "Remember this" in the share sheet

Turn on **Show in Share Sheet** for URLs and text, then POST
`{"kind": "link", "content": Shortcut Input}` to `/api/v1/phone/share`.

Android works the same way with Tasker's HTTP Request action. Reaching the
server from outside the house: [remote-access.md](remote-access.md).
