"""Answers someone who spoke in a room: the turn runs here, her voice comes out of that room's speaker.

The voice service only passes on words meant for her (docs/voice-pipeline.md). Someone whose voice she surely
doesn't know gets a polite no: no answer, no tools, nothing kept (ADR 0019). A voice can be imitated or played
back, so nothing risky is ever approved by voice: approvals stay on the phone and the app.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Callable, Coroutine
from datetime import datetime
from typing import Any

from thea_agent.api.v1.schemas import (
    MAX_MESSAGE_CHARS,
    ChatRequest,
    LiveHeard,
    StreamApproval,
    StreamAudio,
    StreamDelta,
    StreamEvent,
    StreamSession,
    StreamSpeechFailed,
    StreamTool,
)
from thea_agent.api.v1.spoken import speak_along
from thea_agent.api.v1.timed import timed
from thea_agent.api.v1.turns import stream_turn
from thea_agent.channels.base import ChannelKind
from thea_agent.channels.voice import RoomVoice, VoiceUnavailable
from thea_agent.core.services import Answering, AppServices
from thea_agent.runtime.modes import wanted
from thea_agent.stats.habits import utc_now
from thea_contracts import VoiceUtterance
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo

logger = logging.getLogger(__name__)

# How sure the voice service must be that words without her name were for her (docs/ambient-and-home.md).
ANSWER_FROM = 0.85
NOT_KNOWN = "I don't know your voice, so I'll sit this one out."
NOT_KNOWN_AGAIN_S = 60  # said once; a television may keep talking
NEEDS_APPROVAL = "I need your okay for that. It's on your phone. "


async def _with_approvals_said(events: AsyncIterator[StreamEvent]) -> AsyncIterator[StreamEvent]:
    async for event in events:
        yield event
        if isinstance(event, StreamApproval):
            yield StreamDelta(text=NEEDS_APPROVAL)


def _asleep(services: AppServices) -> bool:
    with transaction(services.session_factory) as session:
        config = config_repo.get_config(session)
        return config is not None and config.mode == mode_repo.ASLEEP


async def answer(
    services: AppServices, heard: VoiceUtterance, voice_id: Callable[[], str | None], *, since: datetime, unsure: bool
) -> None:
    room = heard.room or "room"
    async with services.room_turn:  # one conversation per house: a second sentence waits for the first
        if await services.control.stopped_since(since):  # "stop" also covers what was still waiting
            return
        if (
            await asyncio.to_thread(_asleep, services)
            and wanted(heard.transcript, mode_repo.ASLEEP) != mode_repo.ACTIVE
        ):
            return
        await services.presence.noticed(room, at=utc_now(), source="voice")
        request = ChatRequest(message=heard.transcript[:MAX_MESSAGE_CHARS], channel=ChannelKind.VOICE, room=room)
        events = _with_approvals_said(stream_turn(services.runner, request, unsure=unsure, uncalled=heard.uncalled))
        speaker = RoomVoice(services.voice, room, uuid.uuid4().hex)
        spoken = speak_along(events, speaker, await asyncio.to_thread(voice_id))
        waiting: list[StreamEvent] | None = [] if heard.uncalled else None  # she may find it wasn't for her
        if waiting is None:
            services.live.publish(LiveHeard(room=room, text=request.message))
        async for event in timed(spoken, services.timings, request.channel):
            if waiting is not None and isinstance(event, StreamSession):
                waiting.append(event)
                continue
            if waiting is not None:
                if services.answering is not None:
                    services.answering.maybe = ""
                services.live.publish(LiveHeard(room=room, text=request.message))
                for held in waiting:
                    services.live.publish(held)
                waiting = None
            if not isinstance(event, StreamAudio):
                services.live.publish(event)
            if isinstance(event, StreamTool) and services.answering is not None:
                services.answering.acted = True
            if isinstance(event, StreamSpeechFailed) and not speaker.interrupted:
                logger.warning("couldn't answer out loud: %s", event.detail)


async def turn_away(services: AppServices, heard: VoiceUtterance, voice_id: Callable[[], str | None]) -> None:
    if await asyncio.to_thread(_asleep, services):
        return
    if not await services.redis.set("voice:turned_away", "1", ex=NOT_KNOWN_AGAIN_S, nx=True):
        return
    voice = await asyncio.to_thread(voice_id)
    if voice is None:
        return
    async with services.room_turn:
        try:
            async for _ in RoomVoice(services.voice, heard.room or "room", uuid.uuid4().hex).synthesize(
                NOT_KNOWN, voice, None
            ):
                pass
        except VoiceUnavailable as err:
            logger.warning("couldn't say no out loud: %s", err)


def start(services: AppServices, heard: VoiceUtterance, voice_id: Callable[[], str | None]) -> None:
    """Answers in the background: the voice service only needs to know the words arrived."""
    if heard.addressed < ANSWER_FROM or not heard.transcript.strip():
        return
    if heard.speaker == "other":
        _in_background(services, turn_away(services, heard, voice_id))
        return
    since = utc_now()
    before = services.answering
    # Adding to words that may have been her own doesn't make them Zach's.
    unsure = heard.over_her or (heard.continues and before is not None and before.unsure)
    if heard.continues and before is not None and not before.acted:
        # They weren't done. What was asked is saved, so the next turn answers both parts as one. What may not
        # have been for her isn't, so it comes along.
        before.task.cancel()
        if before.maybe:
            joined = f"{before.maybe}\n\n{heard.transcript}"
            heard = heard.model_copy(update={"transcript": joined, "uncalled": True})

    task = _in_background(services, answer(services, heard, voice_id, since=since, unsure=unsure))
    services.answering = Answering(task, unsure, maybe=heard.transcript if heard.uncalled else "")


def _in_background(services: AppServices, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
    async def run() -> None:
        try:
            await work
        except Exception as err:  # nobody is waiting on this task; never log the words
            logger.error("a spoken turn failed (%s)", type(err).__name__)

    task = asyncio.create_task(run())
    services.background.add(task)
    task.add_done_callback(services.background.discard)
    return task
