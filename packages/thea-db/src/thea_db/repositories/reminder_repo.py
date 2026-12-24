"""Reminders and timers (thea.reminders). Callers own the transaction."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Table, func, insert, select, update
from sqlalchemy.orm import Session

from thea_db.models.thea import Reminders

_reminders = cast(Table, Reminders.__table__)


@dataclass(frozen=True)
class Reminder:
    id: int
    text: str
    due_at: datetime


def _row(r: Any) -> Reminder:
    return Reminder(r["id"], r["text"], r["due_at"])


def add(session: Session, text: str, due_at: datetime, *, at: datetime) -> Reminder:
    new_id = session.execute(
        insert(_reminders).values(text=text, due_at=due_at, notify_at=due_at, created_at=at).returning(_reminders.c.id)
    ).scalar_one()
    return Reminder(new_id, text, due_at)


def open_reminders(session: Session) -> list[Reminder]:
    """Not ticked off yet, soonest first; ones already told about are still open."""
    rows = session.execute(
        select(_reminders).where(_reminders.c.done_at.is_(None)).order_by(_reminders.c.due_at, _reminders.c.id)
    ).mappings()
    return [_row(r) for r in rows]


def count_open(session: Session) -> int:
    query = select(func.count()).select_from(_reminders).where(_reminders.c.done_at.is_(None))
    return session.execute(query).scalar_one()


def finish(session: Session, reminder_id: int, *, at: datetime) -> bool:
    done = session.execute(
        update(_reminders)
        .where(_reminders.c.id == reminder_id, _reminders.c.done_at.is_(None))
        .values(done_at=at)
        .returning(_reminders.c.id)
    )
    return done.first() is not None


def claim_due(session: Session, now: datetime, *, retry_at: datetime) -> list[Reminder]:
    """Those to tell about now. Each comes back at `retry_at` unless `told` is called first."""
    rows = session.execute(
        update(_reminders)
        .where(_reminders.c.notify_at <= now, _reminders.c.done_at.is_(None))
        .values(notify_at=retry_at)
        .returning(_reminders)
    ).mappings()
    return [_row(r) for r in rows]


def told(session: Session, reminder_ids: Sequence[int]) -> None:
    session.execute(update(_reminders).where(_reminders.c.id.in_(reminder_ids)).values(notify_at=None))
