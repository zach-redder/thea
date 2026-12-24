"""Voice service: turns text into speech and recordings into text, for the agent only."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version

import httpx
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from thea_contracts import MAX_RECORDING_BYTES, SpeakCommand, SynthesizeCommand, Transcript
from thea_voice.config import get_settings
from thea_voice.input.stt import Ears, HearingUnavailable, UnreadableAudio, Whisper
from thea_voice.output.tts import ElevenLabs, SpeechUnavailable
from thea_voice.security import require_token

SERVICE = "thea-voice"
PORT = 8010
TTS_TIMEOUT_S = 20.0
# Conversations have pauses. httpx drops idle connections after 5 s, and reopening one costs ~200 ms.
KEEP_OPEN = httpx.Limits(keepalive_expiry=300)


def create_app(mouth: ElevenLabs | None = None, ears: Ears | None = None) -> FastAPI:
    hearing: Ears = ears or Whisper()
    http: httpx.AsyncClient | None = None
    if mouth is None:
        key = get_settings().elevenlabs_api_key
        http = httpx.AsyncClient(timeout=TTS_TIMEOUT_S, limits=KEEP_OPEN)
        mouth = ElevenLabs(key.get_secret_value() if key else None, http)
    speaking = mouth

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        warming = asyncio.create_task(asyncio.to_thread(hearing.warm_up))
        yield
        warming.cancel()
        if http:
            await http.aclose()

    app = FastAPI(title="THEA Voice", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE, "version": version(SERVICE)}

    @app.post("/api/v1/synthesize", dependencies=[Depends(require_token)])
    async def synthesize(command: SynthesizeCommand) -> StreamingResponse:
        """Raw 16-bit mono PCM at SPEECH_SAMPLE_RATE, streamed as it's made."""
        audio = speaking.stream(command.text, command.voice, command.previous_text)
        try:
            # Wait for the first piece, so a failure is an honest 502 and not a 200 that goes quiet.
            first = await anext(audio, b"")
        except SpeechUnavailable as err:
            raise HTTPException(502, str(err)) from err

        async def body() -> AsyncIterator[bytes]:
            yield first
            async for chunk in audio:
                yield chunk

        return StreamingResponse(body(), media_type="audio/pcm")

    @app.post("/api/v1/transcribe", dependencies=[Depends(require_token)])
    async def transcribe(request: Request) -> Transcript:
        """The body is the recording itself, in whatever container the browser made (WebM, MP4)."""
        audio = bytearray()
        async for chunk in request.stream():
            audio += chunk
            if len(audio) > MAX_RECORDING_BYTES:
                raise HTTPException(413, "That recording is too long.")
        try:
            return Transcript(text=await asyncio.to_thread(hearing.transcribe, bytes(audio)))
        except HearingUnavailable as err:
            raise HTTPException(503, str(err)) from err
        except UnreadableAudio as err:
            raise HTTPException(422, "I couldn't make out that recording.") from err

    @app.post("/api/v1/speak", status_code=501, dependencies=[Depends(require_token)])
    async def speak(command: SpeakCommand) -> dict[str, str]:
        """Play speech in the requested rooms; needs room speakers. See docs/voice-pipeline.md."""
        return {"detail": "room speakers aren't set up yet"}

    return app


app = create_app()


def run() -> None:
    uvicorn.run("thea_voice.main:app", host="0.0.0.0", port=PORT)  # noqa: S104 -- LAN/container service
