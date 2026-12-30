# 0015: "Hey THEA" is found in a local transcript, not by a wake-word engine

**Status:** accepted (2026-12-24). Refines [0005](0005-voice-stack.md).

## Context

0005 planned Porcupine for the wake word. That needs an account, an access key
and a trained keyword file, and it only says *that* she was called, not what
was asked. The machine running voice has a GPU that transcribes a short
sentence in under half a second.

## Decision

- **Voice detector → Whisper → look for her name.** Whatever Silero marks as
  speech is transcribed on this machine; `WakePhrase` checks whether it calls
  her. "Hey THEA" always works, and so does `thea.config.wake_word`.
- **Speech that isn't for her is dropped on the spot.** It exists only in
  memory: never sent to the agent, stored or logged. Libraries that log
  recordings stay below INFO.
- **A follow-up needs no name for 8 seconds** after she finishes talking or is
  called. In that window, passing words don't count: "hello" never, "okay" or
  "yeah" only when she just asked a question.
- **What starts while she's talking may be her own voice**, so then only her
  name counts. "Hey THEA, stop" interrupts her.
- **Recognition is hinted with "Hey Thea"**; without it a short "Hey Thea" came
  out as "Hey dear". Noise then reads as just "Thea", so her bare name means
  nothing.
- **The switch is `thea.config.is_listening`**, held by the agent. Off releases
  the microphone.
- **The first room is the PC itself** (`VOICE_ROOM`), through PortAudio.
- **Nothing risky is approved by voice** until she can tell voices apart
  (Phase 8). Approvals go to the phone and the app.

## Consequences

- No extra account, key or model, and any phrase works without training.
- The GPU works whenever someone talks near a microphone. Many rooms on a
  small CPU would need a cheap engine in front; it would replace `WakePhrase`.
- Anyone in the room can talk to her, and in the follow-up window so can a
  sentence meant for someone else.
