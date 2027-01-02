"""The life log: what Zach did, day by day, put together from where each thing is kept. Nothing is stored twice.

What she *knows* stays out of it: a preference belongs to no day. Of the memories only what happened counts:
a day on a connected account, what he saved from his phone, and life events.
Days are local dates in the timezone passed in. Callers own the transaction.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, cast
from zoneinfo import ZoneInfo

from sqlalchemy import (
    Date,
    DateTime,
    Integer,
    Subquery,
    Table,
    Text,
    case,
    func,
    literal,
    null,
    or_,
    select,
    union,
    union_all,
)
from sqlalchemy import cast as sql_cast
from sqlalchemy.orm import Session

from thea_db.models.identity import HabitLogs, Routines
from thea_db.models.stats import Metrics
from thea_db.models.thea import Conversations, FocusSessions, Memories, Tasks
from thea_db.repositories.memory_repo import ACCOUNT_SOURCE, ACTIVE

_tasks = cast(Table, Tasks.__table__)
_sessions = cast(Table, FocusSessions.__table__)
_logs = cast(Table, HabitLogs.__table__)
_habits = cast(Table, Routines.__table__)
_talks = cast(Table, Conversations.__table__)
_memories = cast(Table, Memories.__table__)
_metrics = cast(Table, Metrics.__table__)

LIFE_EVENT = 5  # the salience of one
LEAST_MINUTES = 1  # a session ended at once was a slip
# What a day looked like in numbers, in this order.
NUMBERS = (("sleep", "hours"), ("activity", "steps"), ("activity", "exercise_minutes"), ("activity", "running_miles"))


@dataclass(frozen=True)
class Moment:
    kind: str  # task, focus, habit, talk or memory
    text: str
    at: datetime | None  # None: only the day is known
    minutes: int | None
    source: str | None  # of a memory


@dataclass(frozen=True)
class LifeDay:
    day: date
    moments: list[Moment] = field(default_factory=list)
    numbers: dict[tuple[str, str], float] = field(default_factory=dict)


def _local(column: Any, tz: ZoneInfo) -> Any:
    return sql_cast(func.timezone(tz.key, column), Date)


def _moments(tz: ZoneInfo) -> Subquery:
    nothing, no_time, no_source = sql_cast(null(), Integer), sql_cast(null(), DateTime(True)), sql_cast(null(), Text)

    def part(kind: str, day: Any, text: Any, at: Any = no_time, minutes: Any = nothing, source: Any = no_source) -> Any:
        return select(
            literal(kind).label("kind"),
            day.label("day"),
            text.label("text"),
            at.label("at"),
            minutes.label("minutes"),
            source.label("source"),
        )

    minutes = sql_cast(func.floor(func.extract("epoch", _sessions.c.ended_at - _sessions.c.started_at) / 60), Integer)
    spent_on = (
        select(func.string_agg(_tasks.c.title, literal(", ")))
        .where(_tasks.c.id == func.any(_sessions.c.task_ids))
        .scalar_subquery()
    )
    source = _memories.c.source
    account = source.startswith(ACCOUNT_SOURCE, autoescape=True)
    # An account's day is kept at noon UTC of that day, which is already tomorrow in Auckland.
    happened = case(
        (account, _local(_memories.c.occurred_at, ZoneInfo("UTC"))), else_=_local(_memories.c.occurred_at, tz)
    )
    return union_all(
        part("task", _tasks.c.done_on, _tasks.c.title, _tasks.c.closed_at).where(_tasks.c.done_on.is_not(None)),
        part(
            "focus", _local(_sessions.c.started_at, tz), func.coalesce(spent_on, ""), _sessions.c.started_at, minutes
        ).where(_sessions.c.ended_at.is_not(None), minutes >= LEAST_MINUTES),
        part("habit", _logs.c.day, _habits.c.routine_name)
        .join_from(_logs, _habits, _habits.c.id == _logs.c.routine_id)
        .where(_logs.c.status == "done"),
        part(
            "talk",
            _local(_talks.c.started_at, tz),
            _talks.c.summary,
            _talks.c.started_at,
            source=literal("conversation:") + sql_cast(_talks.c.id, Text),
        ).where(func.coalesce(_talks.c.summary, "") != "", _talks.c.private.is_not(True)),
        part(
            "memory",
            happened,
            _memories.c.content,
            case((account, no_time), else_=_memories.c.occurred_at),
            source=source,
        ).where(
            _memories.c.status == ACTIVE,
            _memories.c.occurred_at.is_not(None),
            or_(account, source.startswith("phone:", autoescape=True), _memories.c.salience >= LIFE_EVENT),
        ),
    ).subquery("moments")


def days(
    session: Session, *, tz: ZoneInfo, offset: int, limit: int, search: str | None = None
) -> tuple[list[LifeDay], int]:
    """The days there's something to say about, newest first. A search keeps only what mentions it."""
    moments = _moments(tz)
    measured = (
        select(_local(_metrics.c.occurred_at, tz).label("day"), _metrics.c.area, _metrics.c.name, _metrics.c.value)
        .where(
            or_(*((_metrics.c.area == area) & (_metrics.c.name == name) for area, name in NUMBERS)),
            _metrics.c.value > 0,
        )
        .subquery("measured")
    )
    wanted = moments.c.text.icontains(search, autoescape=True) if search else literal(True)
    with_moments = select(moments.c.day).where(wanted)
    every = (with_moments.distinct() if search else union(with_moments, select(measured.c.day))).subquery("every")
    total = session.execute(select(func.count()).select_from(every)).scalar_one()
    found = session.execute(select(every.c.day).order_by(every.c.day.desc()).offset(offset).limit(limit)).scalars()
    page = {day: LifeDay(day) for day in found}
    if not page:
        return [], int(total)
    rows = session.execute(
        select(moments)
        .where(moments.c.day.in_(page), wanted)
        .order_by(moments.c.at.nulls_last(), moments.c.kind, moments.c.text)
    ).mappings()
    for r in rows:
        page[r["day"]].moments.append(Moment(r["kind"], r["text"], r["at"], r["minutes"], r["source"]))
    numbers: dict[date, dict[tuple[str, str], float]] = defaultdict(dict)
    for day, area, name, value in session.execute(select(measured).where(measured.c.day.in_(page))):
        numbers[day][(area, name)] = float(value)
    for day, by_name in numbers.items():
        page[day].numbers.update({key: by_name[key] for key in NUMBERS if key in by_name})
    return list(page.values()), int(total)
