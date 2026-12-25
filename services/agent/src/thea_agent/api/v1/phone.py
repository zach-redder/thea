"""Phone -> THEA: context pushed by automations, and things shared from the share sheet.

THEA -> phone goes the other way, over Web Push (docs/integrations.md#phone).
"""

import asyncio

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import (
    ChatRequest,
    ChatResponse,
    PhoneAction,
    PhoneContextResponse,
    ShareRequest,
    ShareResponse,
)
from thea_agent.api.v1.timed import timed
from thea_agent.api.v1.turns import run_turn, stream_turn
from thea_agent.channels.base import ChannelKind
from thea_agent.core.services import AppServices, Services
from thea_agent.memory.operations import MemoryOp
from thea_agent.stats.habits import utc_now
from thea_contracts import PhoneContext
from thea_db.db import transaction
from thea_db.repositories import config_repo, memory_repo, mode_repo, phrase_repo

router = APIRouter(prefix="/phone", tags=["phone"])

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


@router.post("/action")
async def action_button(request: PhoneAction, services: Services) -> ChatResponse:
    """The Action button: does the phrase chosen for it, or the message sent along. Whatever would ask still asks."""

    def chosen() -> str | None:
        with transaction(services.session_factory) as session:
            phrase = phrase_repo.on_button(session)
            return phrase.phrase if phrase else None

    message = request.message or await asyncio.to_thread(chosen)
    if message is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "No phrase is on the button yet. Choose one in the app.")
    turn = stream_turn(services.runner, ChatRequest(message=message, channel=ChannelKind.PHONE))
    return await run_turn(timed(turn, services.timings, ChannelKind.PHONE))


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
