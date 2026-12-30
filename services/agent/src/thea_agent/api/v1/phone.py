"""Phone -> THEA: context pushed by automations, and things shared from the share sheet.

THEA -> phone goes the other way, over Web Push (docs/integrations.md#phone).
"""

import asyncio
import io
import logging
import wave
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Response, status

from thea_agent.api.v1.schemas import (
    ChatRequest,
    PhoneAction,
    PhoneContextResponse,
    PhoneReply,
    ShareRequest,
    ShareResponse,
    StreamApproval,
    StreamDone,
    StreamError,
    StreamEvent,
)
from thea_agent.api.v1.spoken import MAX_SPOKEN_CHARS
from thea_agent.api.v1.timed import timed
from thea_agent.api.v1.turns import stream_turn
from thea_agent.api.v1.voice import chosen_voice
from thea_agent.channels.base import ChannelKind
from thea_agent.channels.push import Note
from thea_agent.channels.voice import VoiceUnavailable
from thea_agent.core.services import AppServices, Services
from thea_agent.memory.operations import MemoryOp
from thea_agent.runtime.answers import SAY, Settled
from thea_agent.runtime.speech import speakable
from thea_agent.stats.habits import utc_now
from thea_contracts import SPEECH_SAMPLE_RATE, PhoneContext
from thea_db.db import transaction
from thea_db.repositories import config_repo, memory_repo, mode_repo, phrase_repo

router = APIRouter(prefix="/phone", tags=["phone"])

logger = logging.getLogger(__name__)

ANSWER_WITHIN_S = 25.0
REPLY_TTL_S = 60 * 60
NEEDS_APPROVAL = "I need your okay for that. It's in your notifications, or press again and say yes."
SETTLED: dict[Settled, str] = {**SAY, "yes": "On it.", "no": "Okay, I won't."}
STILL_WORKING = "Still working on it. I'll send you a notification when it's done."
NOTHING_HEARD = "I didn't catch anything."
BROKE = "Something went wrong on my end. Try that again."

MAX_TITLE_CHARS = 80  # with the longest content, still fits in one memory


async def _private(services: AppServices) -> bool:
    def read() -> bool:
        with transaction(services.session_factory) as session:
            config = config_repo.get_config(session)
        return config is not None and (config.privacy_mode or config.mode == mode_repo.OFF)

    return await asyncio.to_thread(read)


@router.post("/context")
async def push_context(context: PhoneContext, services: Services) -> PhoneContextResponse:
    """Arriving home, focus mode changed, battery low: events, not a constant stream.

    Only the fields sent change; null clears one. Nothing is kept in private mode or while she's off.
    """
    if await _private(services):
        await services.phone.clear()
        return PhoneContextResponse(kept=False)
    sent = context.model_dump(include=context.model_fields_set - {"kind", "source"})
    await services.phone.update(sent, at=utc_now())
    return PhoneContextResponse(kept=True)


async def answer_soon(
    events: AsyncIterator[StreamEvent],
    later: Callable[[str], Awaitable[None]],
    tasks: set[asyncio.Task[None]],
    *,
    within_s: float,
) -> str:
    """Her reply, or after `within_s` (or once she needs an okay) a word that it's coming: `later` gets it then.

    A Shortcut gives up on a request that takes too long, and an approval can take two minutes.
    """
    first: asyncio.Future[str] = asyncio.get_running_loop().create_future()

    async def run() -> None:
        reply = BROKE
        try:
            async for event in events:
                if isinstance(event, StreamApproval) and not first.done():
                    first.set_result(NEEDS_APPROVAL)
                if isinstance(event, StreamDone | StreamError) and event.reply:
                    reply = event.reply
        except Exception as err:  # never log the words
            logger.error("a turn from the phone failed (%s)", type(err).__name__)
        if first.done():
            await later(reply)
        else:
            first.set_result(reply)

    task = asyncio.create_task(run())
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    await asyncio.wait({first}, timeout=within_s)
    if not first.done():
        first.set_result(STILL_WORKING)
    return first.result()


async def _notify(services: AppServices, reply: str) -> None:
    await services.notifier.notify(Note("THEA", reply, tag="phone-reply"), ttl_s=REPLY_TTL_S)


@router.post("/action")
async def action_button(request: PhoneAction, services: Services) -> PhoneReply:
    """The Action button: does what was dictated, or the phrase chosen for it. Whatever would ask still asks."""

    def chosen() -> str | None:
        with transaction(services.session_factory) as session:
            phrase = phrase_repo.on_button(session)
            return phrase.phrase if phrase else None

    message = request.message if request.message is not None else await asyncio.to_thread(chosen)
    if message is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "No phrase is on the button yet. Choose one in the app.")
    if not message.strip():
        return PhoneReply(reply=NOTHING_HEARD)

    settled = await services.answers.settle(message)
    if settled is not None and settled in SETTLED:
        return PhoneReply(reply=SETTLED[settled])

    async def later(reply: str) -> None:
        await _notify(services, reply)

    # The phone reads the reply out, so it's written like speech.
    turn = stream_turn(services.runner, ChatRequest(message=message, channel=ChannelKind.VOICE))
    events = timed(turn, services.timings, ChannelKind.PHONE)
    return PhoneReply(reply=await answer_soon(events, later, services.background, within_s=ANSWER_WITHIN_S))


def _wav(samples: bytes) -> bytes:
    """The voice service sends bare samples; a phone needs a file it can play."""
    file = io.BytesIO()
    with wave.open(file, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(SPEECH_SAMPLE_RATE)
        sound.writeframes(samples)
    return file.getvalue()


@router.post("/talk", response_class=Response, responses={200: {"content": {"audio/wav": {}}}})
async def talk(request: PhoneAction, services: Services) -> Response:
    """The Action button, answered as a sound in her own voice. If she can't speak, the answer is a notification."""
    reply = (await action_button(request, services)).reply
    voice = await asyncio.to_thread(chosen_voice, services)
    try:
        if voice is None:
            raise VoiceUnavailable("No voice is chosen in THEA's settings.")
        said = services.voice.synthesize(speakable(reply)[:MAX_SPOKEN_CHARS], voice, None)
        samples = b"".join([chunk async for chunk in said])
    except VoiceUnavailable as err:
        await _notify(services, reply)
        raise HTTPException(err.status, str(err)) from err
    return Response(_wav(samples), media_type="audio/wav")


@router.post("/share")
async def share(request: ShareRequest, services: Services) -> ShareResponse:
    """Remember what was shared, as is."""
    title = " ".join((request.title or "").split())[:MAX_TITLE_CHARS].strip()
    lead = "Saved a link:" if request.kind == "link" else "Saved from the phone:"
    op = MemoryOp(op="remember", content=" ".join(filter(None, (lead, title, request.content.strip()))))
    now = utc_now()
    if await _private(services):
        raise HTTPException(status.HTTP_409_CONFLICT, "Privacy mode is on, so that wasn't kept.")
    vectors = await services.writer.embed([op])

    def store() -> bool:
        with transaction(services.session_factory) as session:
            config = config_repo.get_config(session)
            if config is not None and config.privacy_mode:  # switched on in the meantime
                return False
            services.writer.apply(session, [op], vectors, source=memory_repo.SHARE_SOURCE, occurred_at=now, now=now)
            return True

    if not await asyncio.to_thread(store):
        raise HTTPException(status.HTTP_409_CONFLICT, "Privacy mode is on, so that wasn't kept.")
    return ShareResponse(remembered=True)
