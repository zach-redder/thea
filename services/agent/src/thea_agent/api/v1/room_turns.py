"""Answers someone who spoke in a room: the turn runs here, her voice comes out of that room's speaker.

The voice service only passes on words meant for her (docs/voice-pipeline.md). A voice that isn't surely Zach's is
answered in a conversation of its own, without tools or anything of his (runtime/guests.py, ADR 0021). When something
needs a yes she says so, and he can answer it out loud (runtime/answers.py, ADR 0025).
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
from thea_agent.channels.voice import RoomVoice
from thea_agent.core.services import Answering, AppServices
from thea_agent.runtime.addressed import SORRY, not_for_her
from thea_agent.runtime.answers import SAY
from thea_agent.runtime.companion import quiet_hours
from thea_agent.runtime.modes import REPLIES, wanted
from thea_agent.stats.habits import utc_now
from thea_contracts import Delivery, VoiceUtterance
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo

logger = logging.getLogger(__name__)

# How sure the voice service must be that words without her name were for her (docs/ambient-and-home.md).
ANSWER_FROM = 0.85
MAX_ASKED = 160  # the rest of a long one is on the screen


def asked(what: str) -> str:
    """Ends as a question, which is how the room knows that a bare "yeah" is meant for her."""
    what = " ".join(what.split()).rstrip(" .?!")
    return f"I need your okay on this one: {what if len(what) <= MAX_ASKED else what[:MAX_ASKED] + '...'}? "


async def with_approvals_said(events: AsyncIterator[StreamEvent]) -> AsyncIterator[StreamEvent]:
    async for event in events:
        yield event
        if isinstance(event, StreamApproval):
            yield StreamDelta(text=asked(event.summary))


async def answer(
    services: AppServices, heard: VoiceUtterance, voice_id: Callable[[], str | None], *, since: datetime, unsure: bool
) -> None:
    room = heard.room or "room"
    async with services.room_turn:  # one conversation per house: a second sentence waits for the first
        if await services.control.stopped_since(since):  # "stop" also covers what was still waiting
            return
        if (
            await asyncio.to_thread(_mode, services) == mode_repo.ASLEEP
            and wanted(heard.transcript, mode_repo.ASLEEP) != mode_repo.ACTIVE
        ):
            return
        await services.presence.noticed(room, at=utc_now(), source="voice")
        request = ChatRequest(message=heard.transcript[:MAX_MESSAGE_CHARS], channel=ChannelKind.VOICE, room=room)
        events = with_approvals_said(stream_turn(services.runner, request, unsure=unsure, uncalled=heard.uncalled))
        speaker = RoomVoice(services.voice, room, uuid.uuid4().hex)
        chosen = await asyncio.to_thread(voice_id)
        services.room_voice = (speaker, chosen) if chosen else None
        # Said over someone else's conversation it would be an interruption, so only when it was surely for her.
        usual = await asyncio.to_thread(usual_delivery, services)
        spoken = speak_along(events, speaker, chosen, usual=usual)
        waiting: list[StreamEvent] | None = [] if heard.uncalled else None  # she may find it wasn't for her
        if waiting is None:
            services.live.publish(LiveHeard(room=room, text=request.message))
        try:
            async for event in timed(spoken, services.timings, request.channel):
                if waiting is not None and isinstance(event, StreamSession):
                    waiting.append(event)
                    continue
                if waiting is not None:
                    for held in waiting:
                        if isinstance(held, StreamSession):
                            services.judge.answered(held.session_id, since)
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
        finally:
            services.room_voice = None


def ask_aloud(services: AppServices, title: str) -> None:
    """A question that came up on the PC, said by whoever is answering in the room. The window shows the rest."""
    if services.room_voice is None:
        return
    speaker, chosen = services.room_voice

    async def say() -> None:
        async for _ in speaker.synthesize(f"I need your okay. {title}", chosen, None):
            pass

    _in_background(services, say())


async def hear(services: AppServices, heard: VoiceUtterance, voice_id: Callable[[], str | None]) -> None:
    """A yes or no goes to what she's asking; anything else is a request."""
    settled = await services.answers.settle(
        heard.transcript,
        speaker=heard.speaker,
        over_her=heard.over_her,
        for_her=heard.addressed >= ANSWER_FROM and not heard.uncalled,
    )
    if settled is not None and services.room_voice is not None:
        services.room_voice[0].carry_on()
    if settled in SAY:
        _in_background(services, _say(services, SAY[settled], heard.room or "room", voice_id))
    if settled is not None and settled != "no, but":
        return
    if heard.speaker == "unclear" and not heard.over_her and services.offers.answers(heard.transcript):
        heard = heard.model_copy(update={"speaker": None})  # a "yeah" says too little to know a voice by
    if heard.speaker == "owner" and not heard.over_her:
        now = utc_now()
        if not_for_her(heard.transcript) and await services.judge.take_back(now):
            _in_background(services, _say(services, SORRY, heard.room or "room", voice_id))
            return
        if not heard.uncalled:
            await services.judge.called(heard.transcript, now)
        elif heard.addressed < ANSWER_FROM:
            _in_background(services, _if_meant(services, heard, voice_id))
            return
    if heard.speaker == "unclear" and heard.uncalled and heard.addressed < ANSWER_FROM:
        _in_background(services, _if_meant(services, heard, voice_id))
        return
    start(services, heard, voice_id)


async def _if_meant(services: AppServices, heard: VoiceUtterance, voice_id: Callable[[], str | None]) -> None:
    """The voice service couldn't tell whether that was for her. Nothing is kept or shown unless it was."""
    if await services.judge.meant(
        heard.transcript, utc_now(), company=heard.company, sure_voice=heard.speaker == "owner"
    ):
        start(services, heard.model_copy(update={"addressed": ANSWER_FROM}), voice_id)


async def _say(services: AppServices, text: str, room: str, voice_id: Callable[[], str | None]) -> None:
    if (chosen := await asyncio.to_thread(voice_id)) is not None:
        async for _ in RoomVoice(services.voice, room, uuid.uuid4().hex).synthesize(text, chosen, None):
            pass


def _mode(services: AppServices) -> str:
    with transaction(services.session_factory) as session:
        config = config_repo.get_config(session)
        return config.mode if config else mode_repo.ACTIVE


def usual_delivery(services: AppServices) -> Delivery | None:
    """Quieter in the quiet hours, unless she chooses otherwise."""
    with transaction(services.session_factory) as session:
        config = config_repo.get_config(session)
    return "soft" if config is not None and quiet_hours(config, utc_now()) else None


def _wake(services: AppServices) -> bool:
    with transaction(services.session_factory) as session:
        return mode_repo.switch(session, mode_repo.ACTIVE, at=utc_now(), by=ChannelKind.VOICE.value)


async def answer_guest(
    services: AppServices, heard: VoiceUtterance, voice_id: Callable[[], str | None], *, since: datetime
) -> None:
    """Someone who isn't surely Zach. This never touches the turn runner, where his tools and his life are."""
    room, unclear = heard.room or "room", heard.speaker == "unclear"

    async def deltas(words: AsyncIterator[str]) -> AsyncIterator[StreamEvent]:
        async for text in words:
            yield StreamDelta(text=text)

    async def awake_again() -> AsyncIterator[str]:
        yield REPLIES[mode_repo.ACTIVE]

    async with services.room_turn:
        if await services.control.stopped_since(since):
            return
        mode = await asyncio.to_thread(_mode, services)
        if mode == mode_repo.ASLEEP and unclear and wanted(heard.transcript) == mode_repo.ACTIVE:
            # Two words say too little to know a voice by, and being awake gives nothing away.
            if await asyncio.to_thread(_wake, services):
                await services.runner.switched(mode_repo.ACTIVE, ChannelKind.VOICE.value)
            words = awake_again()
        elif mode in (mode_repo.ASLEEP, mode_repo.OFF):
            return
        else:
            words = services.guests.reply(heard.transcript[:MAX_MESSAGE_CHARS], room, unclear=unclear)
        speaker = RoomVoice(services.voice, room, uuid.uuid4().hex)
        # Not shown in the app: it isn't part of his conversation, and guests aren't written down.
        async for event in speak_along(deltas(words), speaker, await asyncio.to_thread(voice_id)):
            if isinstance(event, StreamSpeechFailed) and not speaker.interrupted:
                logger.warning("couldn't answer a guest out loud: %s", event.detail)


def _start_guest(services: AppServices, heard: VoiceUtterance, voice_id: Callable[[], str | None]) -> None:
    before = services.answering_guest
    if heard.continues and before is not None and not before.task.done():
        before.task.cancel()
        heard = heard.model_copy(update={"transcript": f"{before.maybe}\n\n{heard.transcript}"})
    task = _in_background(services, answer_guest(services, heard, voice_id, since=utc_now()))
    services.answering_guest = Answering(task, maybe=heard.transcript)


def start(services: AppServices, heard: VoiceUtterance, voice_id: Callable[[], str | None]) -> None:
    """Answers in the background: the voice service only needs to know the words arrived."""
    if heard.addressed < ANSWER_FROM or not heard.transcript.strip():
        return
    if heard.speaker in ("other", "unclear"):
        _start_guest(services, heard, voice_id)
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
