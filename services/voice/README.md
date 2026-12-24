# voice

*Codename: senses (ears) + muscles (voice).* Everything THEA hears and says.
Always on and local:
- **Input:** VAD → wake word / ambient relevance → speech-to-text → speaker
  ID → `VoiceUtterance` trigger to the agent.
- **Output:** `SpeakCommand` → TTS → Snapcast, to the right room.

It filters, it doesn't think: no LLM calls, no database, and raw audio never
leaves memory.

```bash
uv sync --all-packages --extra schema --extra stt    # speech recognition (part of `just setup`)
just voice
```

## Layout

```
src/thea_voice/
  main.py              /health, POST /api/v1/synthesize, /transcribe, /speak (auth'd)
  pipeline.py          frame pipeline wiring (Pipecat-style)
  buffer.py            in-memory rolling buffer
  publisher.py         triggers -> agent
  input/               vad, wake_word, stt, diarization, relevance_filter
  output/              tts, snapcast
models/                downloaded weights (gitignored)
```

**Status:** `output/tts.py` and `input/stt.py` serve the app. The room pipeline
is a skeleton. Design: [docs/voice-pipeline.md](../../docs/voice-pipeline.md).
