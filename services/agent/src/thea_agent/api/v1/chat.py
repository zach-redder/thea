"""Text chat: the endpoint the web app, the phone PWA and iOS Shortcuts call."""

import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from thea_agent.api.v1.schemas import ChatRequest, ChatResponse
from thea_agent.api.v1.spoken import speak_along
from thea_agent.api.v1.turns import run_turn, stream_turn
from thea_agent.core.services import AppServices, Services
from thea_db.db import transaction
from thea_db.repositories import config_repo

router = APIRouter(prefix="/chat", tags=["chat"])


def _voice_id(services: AppServices) -> str | None:
    with transaction(services.session_factory) as session:
        config = config_repo.get_config(session)
        return config.voice if config else None


@router.post("")
async def chat(request: ChatRequest, services: Services) -> ChatResponse:
    return await run_turn(services.runner, request)


@router.post("/stream")
async def chat_stream(request: ChatRequest, services: Services) -> StreamingResponse:
    """Same as /chat, but the reply streams back as Server-Sent Events (session, delta..., done | error).

    With `speak`, `audio` events carry her voice; they can go on after `done`, until the stream closes.
    """
    turn = stream_turn(services.runner, request)
    if request.speak:
        turn = speak_along(turn, services.voice, await asyncio.to_thread(_voice_id, services))

    async def events() -> AsyncIterator[str]:
        async for event in turn:
            yield f"event: {event.type}\ndata: {event.model_dump_json()}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
