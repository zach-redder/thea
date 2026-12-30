"""Conversation history for the dashboard (Logs) and for reloading the talk screen."""

import asyncio
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import (
    ListRequest,
    SessionDetail,
    SessionEndRequest,
    SessionEndResponse,
    SessionListResponse,
    SessionMessage,
    SessionSummary,
    SessionToolCall,
)
from thea_agent.core.services import AppServices, Services
from thea_agent.runtime.loop import CONTINUITY_WINDOW
from thea_db.db import transaction
from thea_db.repositories import conversation_repo, tool_repo

router = APIRouter(tags=["sessions"])


@router.post("/sessions/list")
async def list_sessions(request: ListRequest, services: Services) -> SessionListResponse:
    def query() -> SessionListResponse:
        with transaction(services.session_factory) as session:
            items, total = conversation_repo.list_conversations(session, offset=request.offset, limit=request.limit)
        return SessionListResponse(
            items=[SessionSummary.model_validate(item, from_attributes=True) for item in items],
            total=total,
            offset=request.offset,
            limit=request.limit,
            has_more=request.offset + len(items) < total,
        )

    return await asyncio.to_thread(query)


def _detail(services: AppServices, session_id: int | None) -> SessionDetail | None:
    with transaction(services.session_factory) as session:
        if session_id is None:
            convo = conversation_repo.latest_active_conversation(session, now=datetime.now(UTC), idle=CONTINUITY_WINDOW)
        else:
            convo = conversation_repo.get_conversation(session, session_id)
        if convo is None:
            return None
        messages = conversation_repo.list_messages(session, convo.id)
        calls = tool_repo.calls_for_conversation(session, convo.id)
    return SessionDetail(
        id=convo.id,
        channel=convo.channel,
        started_at=convo.started_at,
        last_active_at=convo.last_active_at,
        ended_at=convo.ended_at,
        summary=convo.summary,
        messages=[SessionMessage.model_validate(m, from_attributes=True) for m in messages],
        tool_calls=[SessionToolCall.model_validate(c, from_attributes=True) for c in calls],
    )


@router.get("/session")
async def get_session(services: Services, id: int | None = None) -> SessionDetail:
    """One conversation with its messages. Without `id`, the current one (what a reloaded client resumes)."""
    detail = await asyncio.to_thread(_detail, services, id)
    if detail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such conversation" if id else "no current conversation")
    return detail


@router.post("/sessions/end")
async def end_session(request: SessionEndRequest, services: Services) -> SessionEndResponse:
    """Close a conversation now (instead of waiting out the idle window) so what was said is remembered."""

    def open_id() -> int | None:
        with transaction(services.session_factory) as session:
            if request.session_id is None:
                convo = conversation_repo.latest_active_conversation(
                    session, now=datetime.now(UTC), idle=CONTINUITY_WINDOW
                )
            else:
                convo = conversation_repo.get_conversation(session, request.session_id)
            return convo.id if convo is not None and convo.ended_at is None else None

    session_id = await asyncio.to_thread(open_id)
    if session_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no open conversation to end")
    result = await services.closer.close(session_id, now=datetime.now(UTC))
    if result is None:
        # Still open: the model was unreachable. The idle sweep retries, so nothing is lost.
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "couldn't reach the model; it will retry on its own")
    return SessionEndResponse(
        session_id=session_id,
        ended=True,
        summary=result.summary,
        remembered=result.report.written if result.report else 0,
    )
