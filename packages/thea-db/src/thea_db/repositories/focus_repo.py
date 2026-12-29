"""Focus sessions, what they were spent in, and what Zach said belongs (thea.focus_*). Callers own the transaction."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Table, insert, or_, select, update
from sqlalchemy.orm import Session

from thea_db.models.thea import FocusRulings, FocusSessions, FocusUses

_sessions = cast(Table, FocusSessions.__table__)
_uses = cast(Table, FocusUses.__table__)
_rulings = cast(Table, FocusRulings.__table__)


@dataclass(frozen=True)
class SessionRow:
    id: int
    task_ids: tuple[int, ...]
    started_at: datetime
    until_at: datetime | None


@dataclass(frozen=True)
class Ruling:
    kind: str
    target: str
    title: str
    fits: bool
    tasks: str


def _session(r: Any) -> SessionRow:
    return SessionRow(r["id"], tuple(r["task_ids"]), r["started_at"], r["until_at"])


def start(session: Session, task_ids: Sequence[int], *, at: datetime, until: datetime | None) -> SessionRow:
    end(session, at=at)
    row = insert(_sessions).values(task_ids=list(task_ids), started_at=at, until_at=until).returning(_sessions)
    return _session(session.execute(row).mappings().one())


def current(session: Session) -> SessionRow | None:
    query = select(_sessions).where(_sessions.c.ended_at.is_(None)).order_by(_sessions.c.id.desc()).limit(1)
    r = session.execute(query).mappings().first()
    return _session(r) if r else None


def end(session: Session, *, at: datetime) -> None:
    session.execute(update(_sessions).where(_sessions.c.ended_at.is_(None)).values(ended_at=at))


def used(session: Session, session_id: int, kind: str, target: str, title: str, seconds: int, *, at: datetime) -> None:
    """Adds to the time in it."""
    same = (_uses.c.session_id == session_id) & (_uses.c.kind == kind) & (_uses.c.target == target)
    more = update(_uses).where(same).values(seconds=_uses.c.seconds + seconds, title=title, last_at=at)
    if session.execute(more.returning(_uses.c.id)).first() is None:
        session.execute(
            insert(_uses).values(
                session_id=session_id, kind=kind, target=target, title=title, seconds=seconds, last_at=at
            )
        )


def rule(session: Session, ruling: Ruling, *, at: datetime) -> None:
    session.execute(
        insert(_rulings).values(
            kind=ruling.kind,
            target=ruling.target,
            title=ruling.title,
            fits=ruling.fits,
            tasks=ruling.tasks,
            created_at=at,
        )
    )


def last_ruling(session: Session, wanted: Sequence[tuple[str, str]]) -> bool | None:
    """What he said last about any of these (kind, target)."""
    either = or_(*((_rulings.c.kind == k) & (_rulings.c.target == t) for k, t in wanted))
    query = select(_rulings.c.fits).where(either).order_by(_rulings.c.id.desc()).limit(1)
    return session.execute(query).scalar_one_or_none()


def rulings(session: Session, *, limit: int) -> list[Ruling]:
    """The latest, for the model to learn from."""
    query = select(_rulings).order_by(_rulings.c.id.desc()).limit(limit)
    return [
        Ruling(r["kind"], r["target"], r["title"], r["fits"], r["tasks"]) for r in session.execute(query).mappings()
    ]
