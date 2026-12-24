"""Runs a chat turn and translates runtime events into the public stream payloads (SSE and WebSocket)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

from thea_agent.api.v1.schemas import (
    ChatRequest,
    ChatResponse,
    StreamDelta,
    StreamDone,
    StreamError,
    StreamEvent,
    StreamSession,
)
from thea_agent.llm.claude_client import TextDelta
from thea_agent.runtime.loop import TurnDone, TurnFailed, TurnRunner, TurnStarted


async def stream_turn(runner: TurnRunner, request: ChatRequest) -> AsyncIterator[StreamEvent]:
    async for event in runner.run(
        request.message, channel=request.channel, session_id=request.session_id, room=request.room
    ):
        match event:
            case TurnStarted(session_id=sid):
                yield StreamSession(session_id=sid)
            case TextDelta(text=text):
                yield StreamDelta(text=text)
            case TurnDone(session_id=sid, reply=reply, created_at=at):
                yield StreamDone(session_id=sid, reply=reply, created_at=at)
            case TurnFailed(session_id=sid, reply=reply, reason=reason):
                yield StreamError(session_id=sid, reply=reply, detail=reason)


async def run_turn(runner: TurnRunner, request: ChatRequest) -> ChatResponse:
    async for event in stream_turn(runner, request):
        if isinstance(event, StreamDone):
            return ChatResponse(session_id=event.session_id, reply=event.reply, created_at=event.created_at)
        if isinstance(event, StreamError) and event.session_id is not None and event.reply is not None:
            return ChatResponse(
                session_id=event.session_id, reply=event.reply, created_at=datetime.now(UTC), degraded=True
            )
    raise RuntimeError("turn ended without a reply")  # the runner always ends with done or error
