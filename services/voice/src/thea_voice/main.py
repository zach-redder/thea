"""Voice service: turns text into speech and recordings into text, for the agent only."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

import httpx
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from thea_contracts import (
    MAX_RECORDING_BYTES,
    RoomStatus,
    SpeakCommand,
    SpeakResult,
    SynthesizeCommand,
    Transcript,
    VoicePrint,
    VoicePrintCommand,
)
from thea_voice.config import get_settings
from thea_voice.input.relevance_filter import addressed
from thea_voice.input.stt import Ears, HearingUnavailable, UnreadableAudio, Whisper
from thea_voice.output.backup import Backup, LocalVoice, Mouth
from thea_voice.output.kept import FOLDER, Kept
from thea_voice.output.speakers import Interrupted, RoomSpeaker
from thea_voice.output.tts import ElevenLabs, SpeechUnavailable
from thea_voice.room import Room, make_room
from thea_voice.security import require_token

SERVICE = "thea-voice"
PORT = 8010
TTS_TIMEOUT_S = 20.0
# Conversations have pauses. httpx drops idle connections after 5 s, and reopening one costs ~200 ms.
KEEP_OPEN = httpx.Limits(keepalive_expiry=300)


def _log_plainly() -> None:
    """Our own INFO lines (timings, devices). Libraries stay quiet: Whisper's INFO describes every recording."""
    ours = logging.getLogger("thea_voice")
    if not ours.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        ours.addHandler(handler)
        ours.setLevel(logging.INFO)


def create_app(
    mouth: Mouth | None = None,
    ears: Ears | None = None,
    speaker: RoomSpeaker | None = None,
    reactions: Path = FOLDER,
) -> FastAPI:
    _log_plainly()
    whisper = Whisper()
    hearing: Ears = ears or whisper
    room: Room | None = None
    http: httpx.AsyncClient | None = None
    local: LocalVoice | None = None
    if mouth is None:
        key = get_settings().elevenlabs_api_key
        http = httpx.AsyncClient(timeout=TTS_TIMEOUT_S, limits=KEEP_OPEN)
        local = LocalVoice()
        mouth = Backup(ElevenLabs(key.get_secret_value() if key else None, http), local)
        settings = get_settings()
        if settings.voice_room and speaker is None:
            speaker = RoomSpeaker(settings.voice_speaker or None)
            room = make_room(
                settings.voice_room,
                agent_url=settings.agent_url,
                token=settings.thea_api_token.get_secret_value() if settings.thea_api_token else None,
                http=http,
                speaker=speaker,
                transcribe=whisper.transcribe_samples,
                microphone=settings.voice_microphone or None,
            )
    speaking = mouth
    kept = Kept(speaking, reactions)
    one_at_a_time = asyncio.Lock()  # sentences play in the order they were sent

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        warming = asyncio.create_task(asyncio.to_thread(hearing.warm_up))
        listening = asyncio.create_task(room.run()) if room else None
        yield
        warming.cancel()
        if listening:
            listening.cancel()
            await asyncio.gather(listening, return_exceptions=True)
        if http:
            await http.aclose()

    app = FastAPI(title="THEA Voice", version=version(SERVICE), lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE, "version": version(SERVICE)}

    @app.post("/api/v1/synthesize", dependencies=[Depends(require_token)])
    async def synthesize(command: SynthesizeCommand) -> Response:
        """Raw 16-bit mono PCM at SPEECH_SAMPLE_RATE, streamed as it's made."""
        if command.reaction:
            try:
                sound = await kept.get(command.text, command.voice, command.delivery)
            except SpeechUnavailable as err:
                raise HTTPException(502, str(err)) from err
            return Response(sound, media_type="audio/pcm")
        audio = speaking.stream(command.text, command.voice, command.previous_text, command.delivery)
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
            text = await asyncio.to_thread(hearing.transcribe, bytes(audio))
            return Transcript(text=text, addressed=addressed(text))
        except HearingUnavailable as err:
            raise HTTPException(503, str(err)) from err
        except UnreadableAudio as err:
            raise HTTPException(422, "I couldn't make out that recording.") from err

    @app.post("/api/v1/speak", dependencies=[Depends(require_token)])
    async def speak(command: SpeakCommand) -> SpeakResult:
        """Say one sentence in this computer's room. Answers once it's all queued to play.

        409 means someone talked over this reply, so the rest of it isn't wanted.
        """
        if speaker is None:
            raise HTTPException(503, "There's no room speaker set up here.")
        if not command.voice:
            raise HTTPException(422, "No voice is chosen in THEA's settings.")
        async with one_at_a_time:
            begins: float | None = None
            try:
                if command.reaction:
                    sound = await kept.get(command.text, command.voice, command.delivery)
                    speaker.murmur(command.text, sound, command.reply_id)
                    return SpeakResult()
                speaker.saying(command.text)
                async for chunk in speaking.stream(
                    command.text, command.voice, command.previous_text, command.delivery
                ):
                    if begins is None:
                        begins = time.monotonic() + speaker.queued
                    speaker.write(chunk, command.reply_id)
            except SpeechUnavailable as err:
                raise HTTPException(502, str(err)) from err
            except Interrupted as err:
                raise HTTPException(409, "interrupted") from err
        return SpeakResult(starts_in=max(0.0, (begins or 0.0) - time.monotonic()))

    @app.get("/api/v1/room", dependencies=[Depends(require_token)])
    async def room_status() -> RoomStatus:
        return room.status() if room else RoomStatus()

    @app.get("/api/v1/voiceprint", dependencies=[Depends(require_token)])
    async def voiceprint() -> VoicePrint:
        return room.voiceprint() if room else VoicePrint()

    @app.post("/api/v1/voiceprint", dependencies=[Depends(require_token)])
    async def set_voiceprint(command: VoicePrintCommand) -> VoicePrint:
        """Learn Zach's voice from what's said in the room next, stop doing that, or forget it."""
        if room is None or not room.set_voiceprint(command.do):
            raise HTTPException(409, "The room isn't listening. Switch that on first.")
        return room.voiceprint()

    @app.post("/api/v1/room/hush", status_code=202, dependencies=[Depends(require_token)])
    async def hush() -> None:
        """Stop talking now. What's left of that reply isn't played either."""
        if speaker is not None:
            speaker.interrupt()

    @app.post("/api/v1/room/wake", status_code=202, dependencies=[Depends(require_token)])
    async def wake() -> None:
        """Listen now, as after "Hey THEA"."""
        if room is None or not room.wake():
            raise HTTPException(409, "The room isn't listening.")

    return app


app = create_app()


def run() -> None:
    uvicorn.run("thea_voice.main:app", host="0.0.0.0", port=PORT)  # noqa: S104 -- LAN/container service
