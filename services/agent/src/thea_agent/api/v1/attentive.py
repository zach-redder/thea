"""Protocols, what she learned from how he takes her remarks, and when she may act without her name (ADR 0028)."""

import asyncio

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import (
    AttentionSwitches,
    DeleteResponse,
    LearnedRemark,
    LearnedState,
    ProtocolItem,
    ProtocolList,
    ProtocolRun,
    ProtocolSaid,
)
from thea_agent.core.services import Services
from thea_agent.runtime import humor, switches
from thea_agent.runtime.protocols import describe
from thea_agent.stats.habits import utc_now
from thea_agent.tools.registry import ToolContext, ToolFailure
from thea_db.db import transaction
from thea_db.repositories import config_repo

router = APIRouter(tags=["attentive"])


async def _context(services: Services) -> ToolContext:
    def read() -> tuple[str | None, str | None]:
        with transaction(services.session_factory) as session:
            config = config_repo.get_config(session)
            return (config.timezone, config.location) if config else (None, None)

    timezone, location = await asyncio.to_thread(read)
    return ToolContext(session_id=0, now=utc_now(), timezone=timezone, location=location)  # no conversation: a button


@router.get("/protocols")
async def list_protocols(services: Services) -> ProtocolList:
    active = await services.protocols.active()
    return ProtocolList(
        active=active.name if active else None,
        items=[
            ProtocolItem(name=p.name, steps=[describe(s) for s in p.start], mood=p.mood, quiet=p.quiet)
            for p in await services.protocols.every()
        ],
    )


@router.post("/protocols/run")
async def run_protocol(request: ProtocolRun, services: Services) -> ProtocolSaid:
    """Starts that one; without a name, ends the one that's on."""
    ctx = await _context(services)
    if request.name is None:
        return ProtocolSaid(said=await services.protocols.end(ctx))
    try:
        return ProtocolSaid(said=await services.protocols.begin(request.name, ctx))
    except ToolFailure as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from err


@router.post("/protocols/decline")
async def decline_protocol(services: Services) -> DeleteResponse:
    """Not now: the one she's offering."""
    offered = services.offers.open is not None
    services.offers.drop()
    return DeleteResponse(deleted=offered)


@router.post("/protocols/delete")
async def delete_protocol(name: str, services: Services) -> DeleteResponse:
    return DeleteResponse(deleted=await services.protocols.remove(name, await _context(services)))


@router.get("/learned")
async def learned(services: Services) -> LearnedState:
    def jokes() -> list[str]:
        with transaction(services.session_factory) as session:
            return list(humor.bits(session))

    found = await services.reception.learned(utc_now())
    return LearnedState(
        remarks=[
            LearnedRemark(kind=r.kind, answered=r.answered, ignored=r.ignored, willing=r.willing) for r in found.remarks
        ],
        wrong=found.wrong,
        missed=found.missed,
        jokes=await asyncio.to_thread(jokes),
    )


@router.post("/learned/forget")
async def forget_learned(services: Services) -> DeleteResponse:
    def forget() -> None:
        with transaction(services.session_factory) as session:
            humor.forget(session)

    await asyncio.to_thread(forget)
    await services.reception.forget()
    return DeleteResponse(deleted=True)


@router.get("/attention")
async def get_attention(services: Services) -> AttentionSwitches:
    def read() -> AttentionSwitches:
        with transaction(services.session_factory) as session:
            return AttentionSwitches(
                name_only=switches.is_on(session, switches.NAME_ONLY),
                bookends=switches.is_on(session, switches.BOOKENDS),
                prepares=switches.is_on(session, switches.PREPARES),
                offers=switches.is_on(session, switches.OFFERS),
                catch_up=switches.is_on(session, switches.CATCH_UP),
                routines=switches.is_on(session, switches.ROUTINES),
                looks=switches.is_on(session, switches.LOOKS),
                finds=switches.is_on(session, switches.FINDS),
            )

    return await asyncio.to_thread(read)


@router.post("/attention")
async def set_attention(request: AttentionSwitches, services: Services) -> AttentionSwitches:
    def save() -> None:
        with transaction(services.session_factory) as session:
            switches.switch(session, switches.NAME_ONLY, request.name_only, at=utc_now())
            switches.switch(session, switches.BOOKENDS, request.bookends, at=utc_now())
            switches.switch(session, switches.PREPARES, request.prepares, at=utc_now())
            switches.switch(session, switches.OFFERS, request.offers, at=utc_now())
            switches.switch(session, switches.CATCH_UP, request.catch_up, at=utc_now())
            switches.switch(session, switches.ROUTINES, request.routines, at=utc_now())
            switches.switch(session, switches.LOOKS, request.looks, at=utc_now())
            switches.switch(session, switches.FINDS, request.finds, at=utc_now())

    await asyncio.to_thread(save)
    return request
