# Modes, phrases, transcripts and what she does unasked

The features Zach listed on 2026-12-24 that weren't built yet, and how they work now. What was left out, and
why, is at the end.

## What she does without asking

She does harmless, reversible things and tells you afterwards ([ADR 0017](decisions/0017-acting-without-asking.md)).

| Without asking | Always asks |
|---|---|
| Lights, plugs, climate, scenes, music | Locks, garage and other covers, scenes that touch them |
| Reminders, habits, goals, belongings, memories | Deleting files or records |
| Events on your own calendar (it can't invite anyone) | Sending an email, message, post or comment |
| New Notion pages, new Drive files, email drafts | Money |
| On the PC: nearly everything, from clicking and typing to games, files and commands ([ADR 0025](decisions/0025-relaxed-and-a-spoken-yes.md)) | On the PC: deleting for good, sending, installing, shutting down, and commands that reach the web after she has read something. Answer with a click, or say yes or no |

**Once she has read something other people wrote** (an email, a web page, a PR, a shared document) in a turn, the
writes that could be steered by it ask again for the rest of that turn. Lights, music, reminders and her own mode don't. With "Relaxed
about permission" on in Settings, none of them do.

## Modes

One mode at a time, in `thea.mode_changes`: one row per stretch, the open row is now.

| Mode | Microphones | Answers | Remembers | Speaks up herself |
|---|---|---|---|---|
| `active` | on, if the switch is on | yes | yes | yes |
| `private` | on, if the switch is on | yes | nothing: no memories, no records, no account events, no phone context | only reminders |
| `asleep` | on, but only "Hey THEA, wake up" counts | in the app | yes | only reminders |
| `off` | closed | no, says she's off | no | no; reminders wait |

"Crashed" can't be chosen. The dashboard shows it when the agent doesn't answer, or when the database, the
short-term store or a microphone that should be open doesn't work.

- There's one THEA and one mode. Whoever switches it (the dashboard, a sentence, the microphone in a room), the
  microphones, the scheduler, the background jobs and every open screen follow within a second; the desktop app and the
  phone only show it. She runs in the background, so it holds with no app open.
- Awake, Zach's own voice is enough and her name isn't needed, once she has learned it
  ([ADR 0019](decisions/0019-knowing-his-voice.md)). When it wasn't meant for her she stays quiet and keeps nothing.
- "Stop", "quiet" and the like always work while she talks or works, from anyone, name or not.
- Switch by voice or text ("go to sleep", "wake up", "private mode", "back to normal", "shut down") or in the
  dashboard. The usual sentences are matched in code, so they work without the model and cost nothing; said any
  other way, she switches herself with a tool (`mode_switch`).
- From `off` only the dashboard or typing brings her back: with the microphones closed she can't hear it.
- "Stop listening" is still the microphone switch. It isn't a mode.
- `thea.config.privacy_mode` follows the mode in the same transaction. A finished day that overlaps a private
  stretch is never turned into a memory (`memory/events.py`).

## Her eyes

"Open your eyes" and "close your eyes" (also "turn the camera on/off") switch the camera in the room, matched in code like the modes. She
sees only while she's awake ([ambient-and-home.md](ambient-and-home.md#cameras)).

## Morning brief

One notification a day, at a time set under Settings: what's first on the calendar, reminders, habits, one line of
account news. `scheduler/brief.py` puts it together in code from the Today page, so it's free and can't invent
anything. If the PC starts late it still comes, for up to two hours. Asleep or off, it waits. It needs
notifications turned on for a device.

## Phrases

`thea.phrases`: words that stand for a request ("movie time" → "dim the living room to 20% and play my film
playlist").

- They count only when they're **the whole sentence**, never inside one.
- In a room, without her name, they also need **4 quiet seconds before**, and she mustn't be in the middle of a
  conversation. With her name, or typed, they always count.
- A phrase stands for a request, not a permission: whatever would ask still asks.
- One phrase can be what `POST /api/v1/phone/action` does when nothing was said, for a second Shortcut.

## Protocols

One name that changes several things at once ([ADR 0028](decisions/0028-attentive.md)). There from the start:

| Say | What happens |
|---|---|
| "Movie night" | Lights low, music paused, windows away, she keeps quiet |
| "Focus" | Lights up, deep focus music, windows away, one-sentence answers, and a [focus session](focus.md#sessions) on what presses most |
| "Game time" | Lights low, music paused, Steam open, a few dry words at most |
| "Wind down" | Low light, calm music, windows away |
| "I'm home" | Lights on, your day on the screen. Happens once |

- **Start:** the name as the whole sentence, with or without "start", "mode" or "protocol". In a room, a name of one word
  ("focus") needs her name first.
- **End:** "end movie night", "movie night is over", or "back to normal". After twelve hours it ends by itself, without
  changing anything back.
- **Steps** are lights, music, opening things, windows (clear, restore, focus, minimize, maximize) and her own panels (day, habits,
  PC), and no more than that. Kinds run at the same time. What isn't connected is skipped; what fails is said.
- **Once:** some only do their steps. Nothing stays on, and what was on before still is.
- **She offers one** when Zach has been in something it goes with (`offer_for`: programs, sites or "any game") for a few seconds. Each once a day;
  three in a row untaken end it. One that was on for a program and keeps her quiet ends ten minutes after Zach moved on
  ([ADR 0033](decisions/0033-offering-a-protocol.md)).
- **Routines:** what Zach starts at about the same time on three days, she asks about ([ADR 0034](decisions/0034-when-it-matters.md)).
- **Meanwhile** the protocol's mood goes with the live context, and it can keep her from making remarks.
- **Make one** by describing it to her. Start, end and remove them in Settings; start and end them from the wheel.

Kept as `thea.prompts` rows with the context `protocol`; the active one is in Redis.

## Transcripts

"Hey THEA, start a transcript" / "stop the transcript", or the buttons on the Transcripts page.

- While one runs, the room's words go to the agent as text, line by line. No audio leaves the voice service or
  touches a disk. She only answers when called by name.
- What the PC plays is written down too, marked `PC:`, so a call has both sides (Windows only, the default
  output device). Her own voice is left out, and so is the call when the microphone hears it from the speakers.
  This is listened to only while a transcript runs. Music with singing gets written down as well.
- On stop, she writes a summary and saves both as one Markdown file in `TRANSCRIPTS_DIR` (default
  `Documents/THEA/Transcripts` on the machine the agent runs on).
- The dashboard's status light shows it for as long as it runs. It ends by itself after 3 hours, or when the
  microphones close.
- Private mode takes no transcripts. Switching to private ends a running one; what was said before is saved,
  nothing after.
- Nothing from a transcript becomes a memory. Other people's words need their agreement: tell them.

## Memory and personal records

- Memory page: add and edit, beside forget and delete. An edit is a correction: the old wording stays as
  history until deleted.
- By voice: `memory_save`, `memory_search`, `memory_forget`.
- `records_search` and `record_save` cover goals, projects, belongings, wardrobe, devices, documents, skills,
  interests and routines. Finances and health aren't in it.
- Private mode refuses all of these except searching and forgetting. The Memory page still works: that's you, by
  hand.
- A corrected note that came from someone else's text still counts as theirs.

## Timings

Each turn leaves its times (never its words) in Redis: understanding, first words, each tool, done, first sound.
The Health page shows the last 50.

## Left out

| Idea | Why |
|---|---|
| ChromaDB | pgvector does this in the database she already has |
| PyAutoGUI | The desktop app does it, and shows what it's about to do |
| ntfy | Web Push reaches the phone without another service |
| MQTT | Home Assistant already speaks it to the devices |
| Snapcast, room mics, cameras, a physical status light | Need hardware ([hardware.md](hardware.md)) |
| Docker images built on every push | CI builds them for `main` and pull requests. Deploying them waits for the home server |
| Self-tuning language | Phase 8, with preferences. It needs weeks of real conversations to learn from |
