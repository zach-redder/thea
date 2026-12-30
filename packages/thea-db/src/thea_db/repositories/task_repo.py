"""What Zach has to do (thea.tasks). Callers own the transaction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, cast

from sqlalchemy import Table, func, insert, select, update
from sqlalchemy.orm import Session

from thea_db.models.thea import Tasks

_tasks = cast(Table, Tasks.__table__)


@dataclass(frozen=True)
class TaskRow:
    id: int
    title: str
    notes: str | None
    project: str | None
    due_on: date | None
    repeats: str | None
    important: bool
    minutes: int | None
    done_on: date | None
    closed_at: datetime | None
    source: str
    source_url: str | None
    created_at: datetime


def _row(r: Any) -> TaskRow:
    return TaskRow(**{name: r[name] for name in TaskRow.__dataclass_fields__})


def add(session: Session, *, at: datetime, **values: Any) -> TaskRow:
    made = session.execute(insert(_tasks).values(created_at=at, **values).returning(_tasks)).mappings().one()
    return _row(made)


def get(session: Session, task_id: int, *, lock: bool = False) -> TaskRow | None:
    query = select(_tasks).where(_tasks.c.id == task_id)
    r = session.execute(query.with_for_update() if lock else query).mappings().first()
    return _row(r) if r else None


def not_closed(session: Session) -> list[TaskRow]:
    """Daily ones too, whether or not it's one of their days."""
    query = select(_tasks).where(_tasks.c.closed_at.is_(None)).order_by(_tasks.c.created_at, _tasks.c.id)
    return [_row(r) for r in session.execute(query).mappings()]


def done_on(session: Session, day: date) -> list[TaskRow]:
    query = select(_tasks).where(_tasks.c.done_on == day).order_by(_tasks.c.updated_at, _tasks.c.id)
    return [_row(r) for r in session.execute(query).mappings()]


def count_open(session: Session) -> int:
    return session.execute(select(func.count()).select_from(_tasks).where(_tasks.c.closed_at.is_(None))).scalar_one()


def known(session: Session, source: str, source_id: str) -> bool:
    """Whether it was found there before, also if it's long done or was removed."""
    query = select(_tasks.c.id).where(_tasks.c.source == source, _tasks.c.source_id == source_id).limit(1)
    return session.execute(query).first() is not None


def open_from(session: Session, source: str) -> dict[str, int]:
    """The ids of what's still open, by what it's called over there."""
    query = select(_tasks.c.source_id, _tasks.c.id).where(_tasks.c.source == source, _tasks.c.closed_at.is_(None))
    return {r.source_id: r.id for r in session.execute(query) if r.source_id}


def titles_from(session: Session, source: str, *, limit: int) -> list[str]:
    """What was ever found there, the newest first."""
    query = select(_tasks.c.title).where(_tasks.c.source == source).order_by(_tasks.c.id.desc()).limit(limit)
    return list(session.scalars(query))


def change(session: Session, task_id: int, *, at: datetime, **values: Any) -> TaskRow:
    changed = update(_tasks).where(_tasks.c.id == task_id).values(updated_at=at, **values).returning(_tasks)
    return _row(session.execute(changed).mappings().one())
