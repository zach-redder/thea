# Voice pipeline

Voice is THEA's main interface. The `voice` service owns **both directions**:
hearing (mic → transcript) and speaking (text → room speakers). The agent
decides what to say; voice decides nothing.

> **Status:** talking in the web app works on phone and desktop, and a computer
> with a microphone can be a room: "Hey THEA" and she answers from its speakers.
> She can learn Zach's voice. Ambient relevance and several synchronized rooms are not built.

## A room: "Hey THEA"

```mermaid
flowchart LR
    mic[Microphone] --> vad{Silero VAD<br/>speech?}
    vad -- no --> drop1[discard]
    vad -- yes --> stt[faster-whisper<br/>on this machine]
    stt --> name{Her name, or<br/>a follow-up?}
    name -- no --> drop2[discard]
    name -- yes --> pub[POST /api/v1/triggers<br/>words only]
    pub --> agent[agent turn] --> say[POST /api/v1/speak] --> out[Speakers]
```

| Part | Module | Notes |
|---|---|---|
| Devices, on/off | `room.py` | Opens the microphone only while the switch is on; reopens one that was unplugged |
| Voice detector | `input/vad.py` | 32 ms frames |
| Sentence | `buffer.py` | In memory only, with 0.4 s from before the first word. Ends after 0.6 s of quiet |
| Her name | `input/wake_word.py` | [ADR 0015](decisions/0015-hey-thea-from-transcripts.md) |
| Who it's for | `pipeline.py` | Name, follow-up window (8 s), passing words, "stop", "stop listening", [phrases, asleep and transcripts](modes-and-commands.md) |
| Whose voice | `input/voiceprint.py` | [Below](#whose-voice-it-is) |
| To the agent | `publisher.py` | Words, never audio |
| Her voice | `output/speakers.py` | Gapless; stops at once when interrupted; soft chimes |

**Set one up:** `VOICE_ROOM=office` in `.env` on the computer with the
microphone, then `just voice`. It uses the system's default devices unless
`VOICE_MICROPHONE` / `VOICE_SPEAKER` name others. Switch listening on under
Settings.

**Without her name:** `input/calls.py` notices another program using the microphone, and the agent decides about unclear
sentences ([ambient-and-home.md](ambient-and-home.md#understanding-when-hes-talking-to-her)).

### Whose voice it is

`just voice-model` downloads the model once. Then Zach reads a short text aloud under
Settings → **Knows your voice** (20 seconds of speech; a chime says it's done). Why and how well it
works: [ADR 0019](decisions/0019-knowing-his-voice.md).

| She hears | What happens |
|---|---|
| Zach | Everything |
| Can't tell (under 1.2 s of sound, noise) | Zach, if Zach's voice was recognized in the last 15 minutes and nobody else spoke since. Otherwise like someone else, and she says she didn't catch who it was |
| Someone else, with her name | She talks with them, without tools or anything of Zach's, and nothing is kept ([ADR 0021](decisions/0021-talking-with-others.md)) |
| Someone else, without her name | An answer only while she's talking with them. "Stop" always stops her |
| Anyone, during a transcript | Written down |

While she learns, what's read out goes nowhere else. Two voices in one reading are noticed and refused, and the
voice she knew before is kept.

## Output: the agent says something

```
agent → POST /api/v1/speak {text, rooms[], voice?} → output/tts.py (ElevenLabs) → output/speakers.py → this computer's speakers
```

- `rooms` empty means "wherever the user is". The agent works out presence and
  passes it in. Voice doesn't detect presence.
- `voice` defaults to `thea.config.voice`. When ElevenLabs can't speak (out of credits,
  offline, no key), `output/backup.py` does, with a voice on this computer.
  `just voice-model` downloads it once.
- `delivery` is how to say it: `dry`, `warm`, `soft` or `quick`.
- `reaction` marks a short "on it" while she's still thinking. It's made once and kept in
  `services/voice/models/reactions/`. What and when: [ADR 0029](decisions/0029-how-she-talks.md).
- The answer's `starts_in` says when the sentence will be heard, so the screen can keep up.
- `reply_id` ties sentences together: once someone interrupts, the rest of that
  reply gets a 409 and the agent stops sending. The written reply is kept.

## Talking in the app

Clients only ever talk to the agent, which passes audio on in memory
([ADR 0014](decisions/0014-voice-in-the-app.md)).

```
mic → POST /api/v1/voice/transcribe → voice :8010 (faster-whisper) → text
text → POST /api/v1/chat/stream {channel: "voice", speak: true}
         agent: tokens → SentenceSplitter → speakable() → voice :8010 (ElevenLabs)
     ← delta, audio, delta, audio, done, audio… on one stream
```

- **Hold** the microphone button to talk; letting go sends it. Sliding a thumb
  off the button doesn't cut you off.
- **Tap** the button or the orb for hands-free: she listens, notices when you
  stop (`lib/voice-gate.ts`), answers aloud, and listens again. Tapping the orb
  while she speaks interrupts her. "Stop" or "that's all" ends it, and so do 90
  quiet seconds.
- She isn't listening while she speaks, so she can't hear herself.
- Losing both voices never costs the written reply.
- **Credits:** spoken messages are always answered aloud. Typed ones are silent
  unless the speaker icon in the message box is on. A reply stops being read
  out after 1,200 characters.

## Latency budget

The goal is about 1.5 s from the end of speech to the first audio:

| Step | Budget |
|---|---|
| End-of-speech detection (VAD) | 300 ms |
| STT (faster-whisper, small/medium on CPU, or GPU) | 300–500 ms |
| Agent: context + first token (Claude, prompt-cached) | 500–700 ms |
| TTS first chunk (streaming) | 200–300 ms |

Measured on 2026-12-24 with an RTX 3060: recognition takes 0.4–0.5 s and starts
during the pause, before she's sure you've finished. The quick model's first
sentence is ready 0.9 s after the words arrive (1.2 s when nothing is cached)
and ElevenLabs adds 0.2–0.3 s. A question that went to the bigger model with a
cold cache took 2.5 s in all. The voice service logs `first sound … ms after
they stopped talking` for every room turn.

Ways to stay inside it:
- Stream everything (LLM tokens into TTS chunks).
- Use the intent router's fast path for device commands.
- Never block on memory extraction, which runs after the reply.

## Hardware

- **Mics:** one ReSpeaker-style USB mic array per room (far-field, with
  on-board beamforming and echo cancellation).
- **Speakers:** any Snapcast client (a Raspberry Pi + speaker per room).
- **Host:** the home server. faster-whisper benefits a lot from a GPU, but
  `small.en` runs acceptably on a modern CPU.

## Framework

The stage-per-module layout follows the frame-pipeline model used by
[Pipecat](https://github.com/pipecat-ai/pipecat): audio frames flow through
processors. Adopting Pipecat itself for the pipeline (it has Silero, Whisper
and ElevenLabs integrations and a FastAPI WebSocket transport) is the
recommended first step when building this service. See
[ADR 0005](decisions/0005-voice-stack.md).

## See also

- [ambient-and-home.md](ambient-and-home.md): how she decides a sentence was meant for her, and what she does with it.
- [persona.md](persona.md#voice-spoken-specifics): writing for the ear and choosing the voice.
- [agent-runtime.md](agent-runtime.md#model-routing-the-speedintelligence-trade): the model tiers that keep spoken replies fast.
