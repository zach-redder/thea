"""Runs a chat turn and translates runtime events into the public stream payloads (SSE and WebSocket)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

from thea_agent.api.v1.schemas import (
    ChatRequest,
    ChatResponse,
    StreamApproval,
    StreamDelta,
    StreamDone,
    StreamError,
    StreamEvent,
    StreamSession,
    StreamTone,
    StreamTool,
)
from thea_agent.llm.claude_client import TextDelta
from thea_agent.runtime.delivery import Tone
from thea_agent.runtime.loop import TurnDone, TurnFailed, TurnRunner, TurnStarted
from thea_agent.tools.executor import ApprovalRequested, ToolFinished, ToolStarted


async def stream_turn(
    runner: TurnRunner, request: ChatRequest, *, unsure: bool = False, uncalled: bool = False
) -> AsyncIterator[StreamEvent]:
    async for event in runner.run(
        request.message,
        channel=request.channel,
        session_id=request.session_id,
        room=request.room,
        unsure=unsure,
        uncalled=uncalled,
    ):
        match event:
            case TurnStarted(session_id=sid):
                yield StreamSession(session_id=sid)
            case TextDelta(text=text):
                yield StreamDelta(text=text)
            case Tone(name=name):
                yield StreamTone(delivery=name)
            case TurnDone(session_id=sid, reply=reply, created_at=at):
                yield StreamDone(session_id=sid, reply=reply, created_at=at)
            case TurnFailed(session_id=sid, reply=reply, reason=reason):
                yield StreamError(session_id=sid, reply=reply, detail=reason)
            case ToolStarted(session_id=sid, call_id=cid, name=name, activity=label):
                yield StreamTool(session_id=sid, call_id=cid, name=name, status="running", label=label)
            case ToolFinished(session_id=sid, call_id=cid, name=name, status=done_status):
                yield StreamTool(session_id=sid, call_id=cid, name=name, status=done_status)  # type: ignore[arg-type]
            case ApprovalRequested():
                yield as_stream(event)


def as_stream(event: ApprovalRequested) -> StreamApproval:
    a = event.approval
    return StreamApproval(
        approval_id=a.id,
        session_id=event.session_id,
        tool=a.tool,
        summary=a.summary,
        arguments=a.arguments,
        expires_at=a.expires_at,
    )


async def run_turn(events: AsyncIterator[StreamEvent]) -> ChatResponse:
    """The whole reply at once, for callers that can't stream."""
    answer: ChatResponse | None = None
    async for event in events:
        if isinstance(event, StreamDone):
            answer = ChatResponse(session_id=event.session_id, reply=event.reply, created_at=event.created_at)
        if isinstance(event, StreamError) and event.session_id is not None and event.reply is not None:
            answer = ChatResponse(
                session_id=event.session_id, reply=event.reply, created_at=datetime.now(UTC), degraded=True
            )
    if answer is not None:
        return answer
    raise RuntimeError("turn ended without a reply")  # the runner always ends with done or error
