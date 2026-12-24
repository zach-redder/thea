"""Habits (identity.routines) and their daily check-offs (identity.habit_logs). Callers own the transaction."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, cast

from sqlalchemy import Table, delete, func, insert, select, update
from sqlalchemy.orm import Session

from thea_db.models.identity import HabitLogs, Routines

_routines = cast(Table, Routines.__table__)
_logs = cast(Table, HabitLogs.__table__)


@dataclass(frozen=True)
class HabitRow:
    id: int
    name: str
    category: str | None
    frequency: str | None
    active: bool


def _row(r: Any) -> HabitRow:
    # A routine typed into the workbook without is_active counts as one he's doing.
    return HabitRow(r["id"], r["routine_name"], r["category"], r["frequency"], r["is_active"] is not False)


def list_habits(session: Session) -> list[HabitRow]:
    rows = session.execute(
        select(_routines)
        .where(_routines.c.is_active.is_not(False))
        .order_by(func.lower(_routines.c.routine_name), _routines.c.id)
    ).mappings()
    return [_row(r) for r in rows]


def get_habit(session: Session, habit_id: int, *, lock: bool = False) -> HabitRow | None:
    query = select(_routines).where(_routines.c.id == habit_id)
    r = session.execute(query.with_for_update() if lock else query).mappings().first()
    return _row(r) if r else None


def find_by_name(session: Session, name: str) -> HabitRow | None:
    """Archived ones too, the active one first."""
    query = select(_routines).where(func.lower(_routines.c.routine_name) == name.lower())
    r = session.execute(query.order_by(_routines.c.is_active.is_(False), _routines.c.id)).mappings().first()
    return _row(r) if r else None


def create_habit(session: Session, *, name: str, frequency: str, category: str | None, at: datetime) -> int:
    values = {"routine_name": name, "frequency": frequency, "category": category, "is_active": True, "updated_at": at}
    return int(session.execute(insert(_routines).values(values).returning(_routines.c.id)).scalar_one())


def update_habit(session: Session, habit_id: int, *, at: datetime, **values: Any) -> None:
    session.execute(update(_routines).where(_routines.c.id == habit_id).values(updated_at=at, **values))


def logs(session: Session, habit_ids: Sequence[int], *, since: date) -> dict[int, dict[date, str]]:
    """Status by day for each habit."""
    found: dict[int, dict[date, str]] = defaultdict(dict)
    rows = session.execute(
        select(_logs.c.routine_id, _logs.c.day, _logs.c.status)
        .where(_logs.c.routine_id.in_(list(habit_ids)), _logs.c.day >= since)
        .order_by(_logs.c.id)
    )
    for routine_id, day, status in rows:
        found[routine_id][day] = status
    return found


def set_log(session: Session, habit_id: int, day: date, status: str | None, notes: str | None, at: datetime) -> None:
    """Replace the day's entry; None clears it. Lock the habit first (get_habit) so two taps can't both insert."""
    session.execute(delete(_logs).where(_logs.c.routine_id == habit_id, _logs.c.day == day))
    if status is not None:
        session.execute(insert(_logs).values(routine_id=habit_id, day=day, status=status, notes=notes, logged_at=at))


def daily_done(session: Session, first: date, last: date) -> dict[date, float]:
    """How many habits were done each day."""
    rows = session.execute(
        select(_logs.c.day, func.count())
        .where(_logs.c.status == "done", _logs.c.day.between(first, last))
        .group_by(_logs.c.day)
    )
    return {day: float(n) for day, n in rows}
