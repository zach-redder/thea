"""Speech for clients: the agent's side of services/voice.

Clients only ever talk to the agent, so recordings and audio pass through here (docs/voice-pipeline.md).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import httpx

from thea_contracts import (
    SPEECH_SAMPLE_RATE,
    Delivery,
    RoomStatus,
    SpeakCommand,
    SpeakResult,
    SynthesizeCommand,
    Transcript,
    VoicePrint,
    VoicePrintCommand,
)

TIMEOUT_S = 30.0
# A tenth of a second of 16-bit audio: small enough to start quickly, big enough not to flood the stream.
CHUNK_BYTES = SPEECH_SAMPLE_RATE * 2 // 10
OFFLINE = "My voice service isn't running."


class VoiceUnavailable(Exception):
    """She can't hear or speak right now. The message is safe to show."""

    def __init__(self, message: str, status: int = 503) -> None:
        super().__init__(message)
        self.status = status


def _failure(response: httpx.Response) -> VoiceUnavailable:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    return VoiceUnavailable(detail if isinstance(detail, str) else "My voice isn't working.", response.status_code)


class VoiceClient:
    def __init__(self, base_url: str, token: str | None, http: httpx.AsyncClient | None = None) -> None:
        self._url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._http = http or httpx.AsyncClient(timeout=TIMEOUT_S)

    async def transcribe(self, audio: bytes) -> Transcript:
        try:
            response = await self._http.post(f"{self._url}/api/v1/transcribe", content=audio, headers=self._headers)
        except httpx.HTTPError as err:
            raise VoiceUnavailable(OFFLINE) from err
        if not response.is_success:
            raise _failure(response)
        return Transcript.model_validate(response.json())

    starts_in = 0.0  # what comes from here is played by whoever asked for it

    async def synthesize(
        self,
        text: str,
        voice: str,
        previous_text: str | None,
        delivery: Delivery | None = None,
        reaction: bool = False,
    ) -> AsyncIterator[bytes]:
        command = SynthesizeCommand(
            text=text, voice=voice, previous_text=previous_text, delivery=delivery, reaction=reaction
        )
        try:
            async with self._http.stream(
                "POST",
                f"{self._url}/api/v1/synthesize",
                json=command.model_dump(mode="json"),
                headers=self._headers,
            ) as response:
                if not response.is_success:
                    await response.aread()
                    raise _failure(response)
                async for chunk in response.aiter_bytes(CHUNK_BYTES):
                    yield chunk
        except httpx.HTTPError as err:
            raise VoiceUnavailable(OFFLINE) from err

    async def speak(self, command: SpeakCommand) -> SpeakResult:
        """Say one sentence in a room; returns once it's queued to play. Status 409: someone interrupted."""
        try:
            response = await self._http.post(
                f"{self._url}/api/v1/speak", json=command.model_dump(mode="json"), headers=self._headers
            )
        except httpx.HTTPError as err:
            raise VoiceUnavailable(OFFLINE) from err
        if not response.is_success:
            raise _failure(response)
        return SpeakResult.model_validate(response.json())

    async def room(self) -> RoomStatus:
        try:
            response = await self._http.get(f"{self._url}/api/v1/room", headers=self._headers)
        except httpx.HTTPError as err:
            raise VoiceUnavailable(OFFLINE) from err
        if not response.is_success:
            raise _failure(response)
        return RoomStatus.model_validate(response.json())

    async def voiceprint(self, command: VoicePrintCommand | None = None) -> VoicePrint:
        """Whether the room knows Zach's voice, after doing `command` if there is one."""
        url = f"{self._url}/api/v1/voiceprint"
        try:
            if command is None:
                response = await self._http.get(url, headers=self._headers)
            else:
                response = await self._http.post(url, json=command.model_dump(mode="json"), headers=self._headers)
        except httpx.HTTPError as err:
            raise VoiceUnavailable(OFFLINE) from err
        if not response.is_success:
            raise _failure(response)
        return VoicePrint.model_validate(response.json())

    async def hush(self) -> None:
        """Silence the room now."""
        try:
            await self._http.post(f"{self._url}/api/v1/room/hush", headers=self._headers)
        except httpx.HTTPError as err:
            raise VoiceUnavailable(OFFLINE) from err

    async def wake(self) -> None:
        """Have the room listen now. Status 409: its microphone is closed."""
        try:
            response = await self._http.post(f"{self._url}/api/v1/room/wake", headers=self._headers)
        except httpx.HTTPError as err:
            raise VoiceUnavailable(OFFLINE) from err
        if not response.is_success:
            raise _failure(response)

    async def aclose(self) -> None:
        await self._http.aclose()


class RoomVoice:
    """One reply said in a room. The audio plays there, so none of it comes back here."""

    def __init__(self, client: VoiceClient, room: str, reply_id: str) -> None:
        self._client = client
        self._room = room
        self.reply_id = reply_id
        self.interrupted = False
        self.starts_in = 0.0  # seconds until the last sentence is heard

    def carry_on(self) -> None:
        """He answered a question of hers. That silenced this reply, so the rest of it goes on as a new one."""
        self.reply_id = uuid.uuid4().hex

    async def synthesize(
        self,
        text: str,
        voice: str,
        previous_text: str | None,
        delivery: Delivery | None = None,
        reaction: bool = False,
    ) -> AsyncIterator[bytes]:
        command = SpeakCommand(
            text=text,
            rooms=[self._room],
            voice=voice,
            reply_id=self.reply_id,
            previous_text=previous_text,
            delivery=delivery,
            reaction=reaction,
        )
        try:
            self.starts_in = (await self._client.speak(command)).starts_in
        except VoiceUnavailable as err:
            self.interrupted = err.status == httpx.codes.CONFLICT
            raise
        return
        yield b""  # makes this an async generator
