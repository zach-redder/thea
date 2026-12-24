"""Request/response models for the public API. JSON is snake_case and timestamps are UTC."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from thea_agent.channels.base import ChannelKind


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str
    version: str


class DependencyStatus(BaseModel):
    name: str
    ok: bool
    detail: str | None = None


class DetailedHealthResponse(HealthResponse):
    dependencies: list[DependencyStatus]


MAX_MESSAGE_CHARS = 8000


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    # None = continue the current conversation (any device, within the continuity window) or start one.
    session_id: int | None = None
    channel: ChannelKind = ChannelKind.WEB
    room: str | None = None
    speak: bool = False  # also say the reply out loud through the voice service


class ChatResponse(BaseModel):
    session_id: int
    reply: str
    created_at: datetime
    # True when the reply is THEA's plain fallback (model unreachable, refusal), not a real answer.
    degraded: bool = False


# Streamed turn events: SSE (`event: <type>`) and WebSocket frames carry the same payloads.
class StreamSession(BaseModel):
    type: Literal["session"] = "session"
    session_id: int


class StreamDelta(BaseModel):
    type: Literal["delta"] = "delta"
    text: str


class StreamDone(BaseModel):
    type: Literal["done"] = "done"
    session_id: int
    reply: str
    created_at: datetime


class StreamError(BaseModel):
    type: Literal["error"] = "error"
    session_id: int | None = None
    reply: str | None = None  # what THEA says instead, when there is a session
    detail: str


StreamEvent = StreamSession | StreamDelta | StreamDone | StreamError


class SessionSummary(BaseModel):
    id: int
    channel: str
    started_at: datetime
    last_active_at: datetime | None
    ended_at: datetime | None
    message_count: int
    preview: str | None


class SessionListResponse(BaseModel):
    items: list[SessionSummary]
    total: int
    offset: int
    limit: int
    has_more: bool


class SessionMessage(BaseModel):
    id: int
    role: str
    content: str
    channel: str | None
    created_at: datetime


class SessionDetail(BaseModel):
    id: int
    channel: str
    started_at: datetime
    last_active_at: datetime | None
    ended_at: datetime | None
    summary: str | None
    messages: list[SessionMessage]


class ListRequest(BaseModel):
    search: str | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=200)


class ApprovalDecision(BaseModel):
    approval_id: str
    approved: bool


class ShareRequest(BaseModel):
    """Something the phone's share sheet sends to THEA ("remember this")."""

    kind: Literal["link", "note", "text"]
    content: str = Field(min_length=1)
    title: str | None = None


class HabitLogRequest(BaseModel):
    habit_id: int
    status: Literal["done", "skipped", "missed"] = "done"
    notes: str | None = None


MemoryStatus = Literal["active", "superseded", "forgotten"]


class MemoryListRequest(BaseModel):
    search: str | None = Field(default=None, max_length=200)
    status: MemoryStatus | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=200)


class MemoryItem(BaseModel):
    id: int
    content: str
    occurred_at: datetime | None
    created_at: datetime | None
    last_recalled_at: datetime | None
    salience: int | None
    status: str
    superseded_by: int | None
    source: str | None
    conversation_id: int | None = Field(description="The conversation it came from, for 'why do you remember this?'")
    related_table: str | None
    related_id: int | None
    related_name: str | None


class MemoryListResponse(BaseModel):
    items: list[MemoryItem]
    total: int
    offset: int
    limit: int
    has_more: bool


class DeleteResponse(BaseModel):
    deleted: bool


class SessionEndRequest(BaseModel):
    session_id: int | None = Field(default=None, description="Defaults to the current conversation")


class SessionEndResponse(BaseModel):
    session_id: int
    ended: bool
    summary: str | None
    remembered: int = Field(description="Memories added, merged or corrected")
