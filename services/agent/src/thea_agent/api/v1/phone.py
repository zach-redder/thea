"""Phone -> THEA: context pushed by automations, and things shared from the share sheet.

THEA -> phone goes the other way, over Web Push (docs/integrations.md#phone).
"""

import asyncio

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import PhoneContextResponse, ShareRequest, ShareResponse
from thea_agent.core.services import AppServices, Services
from thea_agent.memory.operations import MemoryOp
from thea_agent.stats.habits import utc_now
from thea_contracts import PhoneContext
from thea_db.db import transaction
from thea_db.repositories import config_repo

router = APIRouter(prefix="/phone", tags=["phone"])

SHARE_SOURCE = "phone:share"
MAX_TITLE_CHARS = 80  # with the longest content, still fits in one memory


async def _private(services: AppServices) -> bool:
    def read() -> bool:
        with transaction(services.session_factory) as session:
            config = config_repo.get_config(session)
        return config is not None and config.privacy_mode

    return await asyncio.to_thread(read)


@router.post("/context")
async def push_context(context: PhoneContext, services: Services) -> PhoneContextResponse:
    """Arriving home, focus mode changed, battery low: events, not a constant stream.

    Only the fields sent change; null clears one. Nothing is kept while privacy mode is on.
    """
    if await _private(services):
        await services.phone.clear()
        return PhoneContextResponse(kept=False)
    sent = context.model_dump(include=context.model_fields_set - {"kind", "source"})
    await services.phone.update(sent, at=utc_now())
    return PhoneContextResponse(kept=True)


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
            services.writer.apply(session, [op], vectors, source=SHARE_SOURCE, occurred_at=now, now=now)
            return True

    if not await asyncio.to_thread(store):
        raise HTTPException(status.HTTP_409_CONFLICT, "Privacy mode is on, so that wasn't kept.")
    return ShareResponse(remembered=True)
