"""Conversations and their messages: the durable record of what was said.

Postgres is the source of truth; Redis (session_store) only caches the active
turns. Callers own the transaction (thea_db.db.transaction).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import Table, delete, func, insert, select, update
from sqlalchemy.orm import Session

from thea_db.models.thea import Conversations, Messages

_conversations = cast(Table, Conversations.__table__)
_messages = cast(Table, Messages.__table__)

ROLES = ("user", "assistant")
_PREVIEW_CHARS = 120


@dataclass(frozen=True)
class ConversationRow:
    id: int
    channel: str
    room: str | None
    started_at: datetime
    last_active_at: datetime | None
    ended_at: datetime | None
    summary: str | None
    private: bool = False  # any turn ran in privacy mode: never distilled into memories


@dataclass(frozen=True)
class ConversationSummary:
    id: int
    channel: str
    started_at: datetime
    last_active_at: datetime | None
    ended_at: datetime | None
    message_count: int
    preview: str | None


@dataclass(frozen=True)
class MessageRow:
    id: int
    conversation_id: int
    role: str
    content: str
    channel: str | None
    model: str | None
    tokens_in: int | None
    tokens_out: int | None
    cache_read_tokens: int | None
    cache_write_tokens: int | None
    latency_ms: int | None
    created_at: datetime


def _conversation(r: Any) -> ConversationRow:
    return ConversationRow(
        id=r["id"],
        channel=r["channel"],
        room=r["room"],
        started_at=r["started_at"],
        last_active_at=r["last_active_at"],
        ended_at=r["ended_at"],
        summary=r["summary"],
        private=bool(r["private"]),
    )


def _message(r: Any) -> MessageRow:
    return MessageRow(**{f: r[f] for f in MessageRow.__dataclass_fields__})


def create_conversation(
    session: Session, *, channel: str, started_at: datetime, room: str | None = None
) -> ConversationRow:
    r = (
        session.execute(
            insert(_conversations)
            .values(channel=channel, room=room, started_at=started_at, last_active_at=started_at)
            .returning(*_conversations.c)
        )
        .mappings()
        .one()
    )
    return _conversation(r)


def get_conversation(session: Session, conversation_id: int) -> ConversationRow | None:
    r = session.execute(select(_conversations).where(_conversations.c.id == conversation_id)).mappings().first()
    return None if r is None else _conversation(r)


def mark_private(session: Session, conversation_id: int) -> None:
    """Permanent: once any turn ran in privacy mode, nothing from this conversation becomes a memory."""
    session.execute(update(_conversations).where(_conversations.c.id == conversation_id).values(private=True))


def move_message(session: Session, message_id: int, conversation_id: int) -> None:
    session.execute(update(_messages).where(_messages.c.id == message_id).values(conversation_id=conversation_id))


def remove_message(session: Session, message_id: int) -> None:
    """For words that turned out not to be for her: they aren't kept."""
    session.execute(delete(_messages).where(_messages.c.id == message_id))


def remove_since(session: Session, conversation_id: int, since: datetime) -> None:
    """Takes back an exchange that was a mistake."""
    session.execute(
        delete(_messages).where(_messages.c.conversation_id == conversation_id, _messages.c.created_at >= since)
    )


def append_message(
    session: Session,
    conversation_id: int,
    *,
    role: str,
    content: str,
    channel: str | None,
    created_at: datetime,
    model: str | None = None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    cache_read_tokens: int | None = None,
    cache_write_tokens: int | None = None,
    latency_ms: int | None = None,
) -> MessageRow:
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}, got {role!r}")
    r = (
        session.execute(
            insert(_messages)
            .values(
                conversation_id=conversation_id,
                role=role,
                content=content,
                channel=channel,
                model=model,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cache_read_tokens=cache_read_tokens,
                cache_write_tokens=cache_write_tokens,
                latency_ms=latency_ms,
                created_at=created_at,
            )
            .returning(*_messages.c)
        )
        .mappings()
        .one()
    )
    session.execute(
        update(_conversations)
        .where(_conversations.c.id == conversation_id)
        .values(last_active_at=func.greatest(func.coalesce(_conversations.c.last_active_at, created_at), created_at))
    )
    return _message(r)


def list_messages(session: Session, conversation_id: int, limit: int | None = None) -> list[MessageRow]:
    """Messages oldest-first. With `limit`, the most recent `limit` messages (still oldest-first)."""
    query = select(_messages).where(_messages.c.conversation_id == conversation_id)
    if limit is None:
        rows = session.execute(query.order_by(_messages.c.created_at, _messages.c.id)).mappings().all()
        return [_message(r) for r in rows]
    recent = session.execute(query.order_by(_messages.c.created_at.desc(), _messages.c.id.desc()).limit(limit))
    return [_message(r) for r in reversed(recent.mappings().all())]


def latest_active_conversation(
    session: Session, *, now: datetime, idle: timedelta, private: bool = False
) -> ConversationRow | None:
    """The most recently active, not-ended conversation within the idle window, on any channel.

    This is what lets a second device pick up the same conversation. Private talk and ordinary talk never
    continue each other.
    """
    r = (
        session.execute(
            select(_conversations)
            .where(
                _conversations.c.ended_at.is_(None),
                _conversations.c.last_active_at >= now - idle,
                _conversations.c.private.is_(True) if private else _conversations.c.private.is_not(True),
            )
            .order_by(_conversations.c.last_active_at.desc(), _conversations.c.id.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    return None if r is None else _conversation(r)


def last_words_at(session: Session) -> datetime | None:
    """When the owner last said or wrote something."""
    return session.execute(select(func.max(_messages.c.created_at)).where(_messages.c.role == "user")).scalar()


def idle_conversations(session: Session, *, now: datetime, idle: timedelta) -> list[int]:
    """Open conversations with no activity for `idle`: ready to close and distill into memories."""
    last = func.coalesce(_conversations.c.last_active_at, _conversations.c.started_at)
    rows = session.execute(
        select(_conversations.c.id)
        .where(_conversations.c.ended_at.is_(None), last < now - idle)
        .order_by(last, _conversations.c.id)
    )
    return [int(r.id) for r in rows]


def end_conversation(session: Session, conversation_id: int, *, ended_at: datetime, summary: str | None = None) -> None:
    values: dict[str, Any] = {"ended_at": ended_at}
    if summary is not None:
        values["summary"] = summary
    session.execute(update(_conversations).where(_conversations.c.id == conversation_id).values(**values))


def list_conversations(session: Session, *, offset: int, limit: int) -> tuple[list[ConversationSummary], int]:
    """Most recently active first, with a message count and a preview of the first message."""
    counts = (
        select(_messages.c.conversation_id, func.count().label("message_count"))
        .group_by(_messages.c.conversation_id)
        .subquery()
    )
    first_message = (
        select(_messages.c.content)
        .where(_messages.c.conversation_id == _conversations.c.id)
        .order_by(_messages.c.created_at, _messages.c.id)
        .limit(1)
        .correlate(_conversations)
        .scalar_subquery()
    )
    query = (
        select(
            _conversations,
            func.coalesce(counts.c.message_count, 0).label("message_count"),
            func.left(first_message, _PREVIEW_CHARS).label("preview"),
        )
        .outerjoin(counts, counts.c.conversation_id == _conversations.c.id)
        .order_by(_conversations.c.last_active_at.desc().nulls_last(), _conversations.c.id.desc())
        .offset(offset)
        .limit(limit)
    )
    rows = session.execute(query).mappings().all()
    total = session.execute(select(func.count()).select_from(_conversations)).scalar_one()
    return [
        ConversationSummary(
            id=r["id"],
            channel=r["channel"],
            started_at=r["started_at"],
            last_active_at=r["last_active_at"],
            ended_at=r["ended_at"],
            message_count=r["message_count"],
            preview=r["preview"],
        )
        for r in rows
    ], total
