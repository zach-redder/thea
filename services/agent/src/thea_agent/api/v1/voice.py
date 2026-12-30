"""Push-to-talk (a recording in, the words out) and the switch for the room microphones.

Recordings are passed on in memory and never kept.
"""

import asyncio

from fastapi import APIRouter, HTTPException, Request, status

from thea_agent.api.v1.schemas import ListeningSwitch, LiveRoom, RoomListening, TranscribeResponse
from thea_agent.channels.voice import VoiceUnavailable
from thea_agent.core.services import AppServices, Services
from thea_agent.runtime import switches
from thea_contracts import (
    MAX_RECORDING_BYTES,
    RoomActivity,
    RoomSettings,
    RoomStatus,
    VoicePrint,
    VoicePrintCommand,
    phrase_key,
)
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo, phrase_repo
from thea_db.repositories.config_repo import ConfigSnapshot

router = APIRouter(prefix="/voice", tags=["voice"])


def _config(services: AppServices) -> ConfigSnapshot | None:
    with transaction(services.session_factory) as session:
        return config_repo.get_config(session)


def chosen_voice(services: AppServices) -> str | None:
    config = _config(services)
    return config.voice if config else None


@router.get("/room")
async def room_settings(services: Services) -> RoomSettings:
    """For the voice service, which asks every couple of seconds. Off closes its microphone."""

    def read() -> tuple[ConfigSnapshot | None, list[str], bool]:
        with transaction(services.session_factory) as session:
            phrases = [phrase_key(p.phrase) for p in phrase_repo.all_phrases(session)]
            return config_repo.get_config(session), phrases, switches.is_on(session, switches.NAME_ONLY)

    config, phrases, name_only = await asyncio.to_thread(read)
    if config is None:
        return RoomSettings(listening=False)
    return RoomSettings(
        listening=config.is_listening and config.mode != mode_repo.OFF,
        wake_word=config.wake_word,
        asleep=config.mode == mode_repo.ASLEEP,
        phrases=[*phrases, *await services.protocols.phrases()],
        name_only=name_only,
        recording=await services.transcripts.started() is not None,
    )


@router.post("/listening")
async def set_listening(switch: ListeningSwitch, services: Services) -> ListeningSwitch:
    def save() -> None:
        with transaction(services.session_factory) as session:
            config_repo.set_listening(session, switch.on)

    await asyncio.to_thread(save)
    return switch


@router.post("/activity", status_code=status.HTTP_202_ACCEPTED)
async def room_activity(now: RoomActivity, services: Services) -> None:
    """From the voice service: passed on to every open screen."""
    services.live.publish(LiveRoom(room=now.room, state=now.state))


@router.post("/wake", status_code=status.HTTP_202_ACCEPTED)
async def wake_room(services: Services) -> None:
    """A tap instead of "Hey THEA". 409 when no room is listening."""
    try:
        await services.voice.wake()
    except VoiceUnavailable as err:
        raise HTTPException(409 if err.status == 409 else 503, str(err)) from err


@router.get("/print")
async def get_voiceprint(services: Services) -> VoicePrint:
    return await _voiceprint(services, None)


@router.post("/print")
async def set_voiceprint(command: VoicePrintCommand, services: Services) -> VoicePrint:
    """Learn Zach's voice in the room, stop learning, or forget it. It stays on that computer (ADR 0019)."""
    return await _voiceprint(services, command)


async def _voiceprint(services: AppServices, command: VoicePrintCommand | None) -> VoicePrint:
    try:
        return await services.voice.voiceprint(command)
    except VoiceUnavailable as err:
        raise HTTPException(409 if err.status == 409 else 503, str(err)) from err


@router.get("/status")
async def listening_status(services: Services) -> RoomListening:
    """The switch, and whether a microphone is really open behind it."""
    config = await asyncio.to_thread(_config, services)
    try:
        room = await services.voice.room()
    except VoiceUnavailable as err:
        room = RoomStatus(problem=str(err))
    return RoomListening(
        on=config is not None and config.is_listening,
        room=room.room,
        listening=room.listening,
        problem=room.problem,
        needs_name=room.needs_name,
        call=room.call,
    )


@router.post("/transcribe")
async def transcribe(request: Request, services: Services) -> TranscribeResponse:
    """The body is the recording itself (WebM or MP4). `text` is empty when nobody spoke."""
    audio = bytearray()
    async for chunk in request.stream():
        audio += chunk
        if len(audio) > MAX_RECORDING_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "That recording is too long.")
    if not audio:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That recording is empty.")
    try:
        heard = await services.voice.transcribe(bytes(audio))
        return TranscribeResponse(text=heard.text, addressed=heard.addressed)
    except VoiceUnavailable as err:
        raise HTTPException(err.status if err.status in (413, 422) else 503, str(err)) from err
