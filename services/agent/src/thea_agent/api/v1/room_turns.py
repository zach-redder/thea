"""Answers someone who spoke in a room: the turn runs here, her voice comes out of that room's speaker.

The voice service only passes on words meant for her (docs/voice-pipeline.md). Whose voice it was isn't
checked yet (Phase 8), so nothing risky is ever approved by voice: approvals stay on the phone and the app.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import datetime

from thea_agent.api.v1.schemas import (
    MAX_MESSAGE_CHARS,
    ChatRequest,
    LiveHeard,
    StreamApproval,
    StreamAudio,
    StreamDelta,
    StreamEvent,
    StreamSpeechFailed,
    StreamTool,
)
from thea_agent.api.v1.spoken import speak_along
from thea_agent.api.v1.timed import timed
from thea_agent.api.v1.turns import stream_turn
from thea_agent.channels.base import ChannelKind
from thea_agent.channels.voice import RoomVoice
from thea_agent.core.services import Answering, AppServices
from thea_agent.runtime.modes import wanted
from thea_agent.stats.habits import utc_now
from thea_contracts import VoiceUtterance
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo

logger = logging.getLogger(__name__)

# How sure the voice service must be that words without her name were for her (docs/ambient-and-home.md).
ANSWER_FROM = 0.85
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
        events = _with_approvals_said(stream_turn(services.runner, request, unsure=unsure))
        speaker = RoomVoice(services.voice, room, uuid.uuid4().hex)
        spoken = speak_along(events, speaker, await asyncio.to_thread(voice_id))
        services.live.publish(LiveHeard(room=room, text=request.message))
        async for event in timed(spoken, services.timings, request.channel):
            if not isinstance(event, StreamAudio):
                services.live.publish(event)
            if isinstance(event, StreamTool) and services.answering is not None:
                services.answering.acted = True
            if isinstance(event, StreamSpeechFailed) and not speaker.interrupted:
                logger.warning("couldn't answer out loud: %s", event.detail)


def start(services: AppServices, heard: VoiceUtterance, voice_id: Callable[[], str | None]) -> None:
    """Answers in the background: the voice service only needs to know the words arrived."""
    if heard.addressed < ANSWER_FROM or not heard.transcript.strip():
        return
    since = utc_now()
    before = services.answering
    # Adding to words that may have been her own doesn't make them Zach's.
    unsure = heard.over_her or (heard.continues and before is not None and before.unsure)
    if heard.continues and before is not None and not before.acted:
        # They weren't done. What was asked is saved, so the next turn answers both parts as one.
        before.task.cancel()

    async def run() -> None:
        try:
            await answer(services, heard, voice_id, since=since, unsure=unsure)
        except Exception as err:  # nobody is waiting on this task; never log the words
            logger.error("a spoken turn failed (%s)", type(err).__name__)

    task = asyncio.create_task(run())
    services.answering = Answering(task, unsure)
    services.background.add(task)
    task.add_done_callback(services.background.discard)
