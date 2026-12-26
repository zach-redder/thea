"""Text chat: the endpoint the web app, the phone PWA and iOS Shortcuts call."""

import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from thea_agent.api.v1.room_turns import usual_delivery, with_approvals_said
from thea_agent.api.v1.schemas import ChatRequest, ChatResponse
from thea_agent.api.v1.spoken import speak_along
from thea_agent.api.v1.timed import timed
from thea_agent.api.v1.turns import run_turn, stream_turn
from thea_agent.api.v1.voice import chosen_voice
from thea_agent.channels.base import ChannelKind
from thea_agent.core.services import Services

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("")
async def chat(request: ChatRequest, services: Services) -> ChatResponse:
    return await run_turn(timed(stream_turn(services.runner, request), services.timings, request.channel))


@router.post("/stream")
async def chat_stream(request: ChatRequest, services: Services) -> StreamingResponse:
    """Same as /chat, but the reply streams back as Server-Sent Events (session, delta..., done | error).

    With `speak`, `audio` events carry her voice; they can go on after `done`, until the stream closes.
    """
    turn = stream_turn(services.runner, request)
    if request.speak:
        voice, usual = await asyncio.gather(
            asyncio.to_thread(chosen_voice, services), asyncio.to_thread(usual_delivery, services)
        )
        reaction = services.reactions.to(request.message) if request.channel == ChannelKind.VOICE else None
        turn = speak_along(with_approvals_said(turn), services.voice, voice, reaction=reaction, usual=usual)
    turn = timed(turn, services.timings, request.channel)

    async def events() -> AsyncIterator[str]:
        async for event in turn:
            yield f"event: {event.type}\ndata: {event.model_dump_json()}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
