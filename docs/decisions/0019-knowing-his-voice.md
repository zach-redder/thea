# 0019: She knows Zach's voice from numbers kept on the PC

**Status:** accepted (2026-12-25). Replaces pyannote in [0005](0005-voice-stack.md). What others get, and what
"can't tell" means, changed in [0021](0021-talking-with-others.md).

## Context

Anyone in the room, and the television, could talk to her. Zach wants her to recognize their voice. That needs
something to compare with, and until now nothing perceptual was written to disk but a transcript's text.

## Decision

- **A small local model** (WeSpeaker ResNet34, run by sherpa-onnx, 25 MB) turns speech into numbers that are close
  together for one person. About 0.1 s for a sentence, done while the words are being recognized. pyannote would
  have needed PyTorch, an account and a token.
- **What's kept is one list of numbers**, averaged over 20 seconds of reading: `services/voice/data/voiceprint.json`
  on the computer with the microphone. It isn't in git, in an image or in the database, and never reaches the agent
  or a cloud service. The recording is thrown away. "Forget my voice" deletes the file.
- **Three answers:** Zach, someone else, or can't tell. Somebody else gets one polite no a minute and nothing else:
  no answer, no tools, nothing remembered. Can't tell (a short word, noise) counts as before,
  because turning Zach away is worse than telling a guest the time.
- **"Stop" works for everyone.** Transcripts write down everyone.
- **It isn't a lock.** A recording of Zach would pass, so approvals still never happen by voice.

Measured with 20 people from a public speech set, 2 seconds each: the right person is recognized 99.2% of the time,
and 0.8% of other voices pass as them. A real room with a far microphone will do worse.
Talking over her is judged the same way: with another voice mixed in at half the loudness the right person was never
taken for someone else, at equal loudness 17% of the time (12 people, 3 seconds).

## Consequences

- Nothing changes until Zach teaches her, in Settings.
- One second of speech says little (7% of the right person missed), so a lone "yes" is never refused.
- A cold or another microphone can lower the likeness. Teaching her again takes half a minute.
