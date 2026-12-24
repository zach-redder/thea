# Voice pipeline

Voice is THEA's main interface. The `voice` service owns **both directions**:
hearing (mic → transcript) and speaking (text → room speakers). The agent
decides what to say; voice decides nothing.

> **Status:** talking in the web app works on phone and desktop: hold the
> microphone, or tap it (or the orb) for hands-free. Room microphones, the wake
> word, speaker ID and room speakers are designed but not built; they need the
> hardware. `--extra stt` installs speech recognition, `--extra models` the
> rest of the room stack.

## Input: cheapest gate first

```mermaid
flowchart LR
    mic[Mic array<br/>per room] --> buf[Rolling buffer<br/>in memory only]
    buf --> vad{Silero VAD<br/>speech?}
    vad -- no --> drop1[discard]
    vad -- yes --> ww{Porcupine<br/>wake word?}
    ww -- yes --> stt[faster-whisper STT]
    ww -- no --> amb{Ambient<br/>relevance filter}
    amb -- not for THEA --> drop2[discard]
    amb -- worth noticing --> stt
    stt --> spk[pyannote<br/>who's speaking?]
    spk --> pub[POST /api/v1/triggers<br/>VoiceUtterance]
```

| Stage | Module | Runs | Notes |
|---|---|---|---|
| Rolling buffer | `buffer.py` | always | A few seconds in RAM, so the words *before* the wake word aren't lost. Never written to disk. |
| VAD | `input/vad.py` | always | Tiny CPU model. Everything below runs only when someone is talking. |
| Wake word | `input/wake_word.py` | on speech | Porcupine with a custom "Hey THEA" keyword (`thea.config.wake_word`). |
| Relevance filter | `input/relevance_filter.py` | on speech without the wake word | Decides whether ambient speech is addressed to THEA or worth noticing. Mostly discards. |
| STT | `input/stt.py` | on a trigger | faster-whisper, run locally. Only the transcript leaves this service. |
| Speaker ID | `input/diarization.py` | on a trigger | An unknown voice sets `speaker=None`, and the agent may switch to `privacy_mode` (no personal details out loud). |
| Publish | `publisher.py` | on a trigger | `VoiceUtterance{transcript, room, speaker, confidence}` → agent. |

## Output: the agent says something

```
agent → POST /api/v1/speak {text, rooms[], voice?} → output/tts.py (ElevenLabs) → output/snapcast.py → room speakers
```

- `rooms` empty means "wherever the user is". The agent works out presence and
  passes it in. Voice doesn't detect presence.
- `voice` defaults to `thea.config.voice`. Put a local TTS (for example Piper)
  behind the same interface as an offline fallback.
- While THEA is speaking, input should mute the wake word for that room, so
  she doesn't trigger herself.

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
- Losing the voice (no key, no credits, service down) never costs the written
  reply.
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

Measured in the app on 2026-12-24 with an RTX 3060, first turn after a pause:
transcription 0.8 s, first words 1.0 s later, first sound 1.3 s after that,
plus 0.8 s of silence before she decides you've finished. That's over budget.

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
