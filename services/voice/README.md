# voice

*Codename: senses (ears) + muscles (voice).* Everything THEA hears and says.
Always on and local:
- **Input:** VAD → wake word / ambient relevance → speech-to-text → speaker
  ID → `VoiceUtterance` trigger to the agent.
- **Output:** `SpeakCommand` → TTS → Snapcast, to the right room.

It filters, it doesn't think: no LLM calls, no database, and raw audio never
leaves memory.

```bash
uv sync --all-packages --extra schema --extra stt --extra room --extra camera   # part of `just setup`
just voice
```

## Layout

```
src/thea_voice/
  main.py              /health, POST /api/v1/synthesize, /transcribe, /speak (auth'd)
  room.py              microphone and speakers of this computer, on/off
  pipeline.py          what was meant for her, and what happens then
  buffer.py            one sentence, in memory
  publisher.py         words -> agent
  input/               vad, wake_word, stt, voiceprint, relevance_filter
  output/              tts, speakers, snapcast (later)
models/                downloaded weights (gitignored)
data/                  Zach's voice, as numbers (gitignored)
```

**Status:** serves the app, and turns this computer into a room when `VOICE_ROOM`
is set. Design: [docs/voice-pipeline.md](../../docs/voice-pipeline.md).
