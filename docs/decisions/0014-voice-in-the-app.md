# 0014: Voice in the app rides on plain HTTP and the chat stream

**Status:** accepted (2026-12-24). Refines [0005](0005-voice-stack.md).

## Context

THEA should talk with Zach on the phone and desktop before any room has a
microphone. The first design sent microphone audio over the agent's WebSocket.
Audio must reach only the agent (one auth boundary), nothing heard may be
written to disk, and losing speech must never lose the reply.

## Decision

- **A recording is one POST, not a stream.** The browser knows when a turn ends
  (the button is let go, or `VoiceGate` hears silence). Transcribing a finished
  sentence takes about 0.4 s on the GPU, so streaming it would add protocol
  for little gain.
- **Her voice comes back on the chat's own SSE stream** as `audio` events,
  beside the text. One request is one turn: stopping it stops both.
- **Raw PCM, played with Web Audio.** Sentences are synthesized one by one and
  have to join without gaps, and the orb needs the real level. MediaSource is
  patchy on iPhones.
- **The agent splits sentences; the voice service only speaks them.** Square
  brackets are removed first: ElevenLabs treats `[tags]` as directions, and
  outside text could contain them.
- **Speech recognition is local** (`large-v3-turbo`): free, private and fast
  enough. Speech is ElevenLabs `eleven_v4_turbo`, their real-time model.
- **She doesn't listen while speaking.** Interrupting is a tap. Talking over
  her needs echo cancellation we can trust, which is a job for the room mics.

## Consequences

- PCM is about 64 KB a second as base64: fine on Wi-Fi and 4G.
- Hands-free needs the page open. "Hey THEA" from across the room still waits
  for the wake word and a microphone in the room.
- The voice service has to run beside the agent (`just voice`). Without it,
  typed chat works as before and the app says her voice isn't running.
