"""stats.metrics: one number per measure per local day, plus daily counts of THEA's own activity.

Days are local dates in the timezone passed in. A sample is stored at local noon of its day, so it
stays on that day across daylight saving. Callers own the transaction.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

from sqlalchemy import Date, Table, delete, func, insert, select, text
from sqlalchemy import cast as sql_cast
from sqlalchemy.orm import Session

from thea_db.models.stats import Metrics
from thea_db.models.thea import Memories, Messages

_metrics = cast(Table, Metrics.__table__)
_messages = cast(Table, Messages.__table__)
_memories = cast(Table, Memories.__table__)

Daily = dict[tuple[str, str], dict[date, float]]  # (area, name) -> day -> value


def _window(first: date, last: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    end = datetime.combine(last + timedelta(days=1), time(), tz)
    return datetime.combine(first, time(), tz).astimezone(UTC), end.astimezone(UTC)


def _day(column: Any, tz: ZoneInfo) -> Any:
    return sql_cast(func.timezone(tz.key, column), Date)


def put(
    session: Session, *, area: str, name: str, day: date, tz: ZoneInfo, value: float, unit: str | None, source: str
) -> None:
    """Set the day's number, replacing an earlier one: a resend or a later sync corrects it."""
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext('stats.metrics'))"))
    begin, end = _window(day, day, tz)
    same_day = (
        _metrics.c.area == area,
        _metrics.c.name == name,
        _metrics.c.occurred_at >= begin,
        _metrics.c.occurred_at < end,
    )
    existing = session.execute(select(_metrics.c.value, _metrics.c.source).where(*same_day)).all()
    if [(float(v), s) for v, s in existing] == [(value, source)]:
        return
    session.execute(delete(_metrics).where(*same_day))
    noon = datetime.combine(day, time(12), tz).astimezone(UTC)
    session.execute(
        insert(_metrics).values(area=area, name=name, value=value, unit=unit, occurred_at=noon, source=source)
    )


def add(session: Session, *, area: str, name: str, day: date, tz: ZoneInfo, by: float, source: str) -> None:
    """Count more on the day's number."""
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext('stats.metrics'))"))
    before = totals(session, area, day, day, tz).get(name, 0.0)
    put(session, area=area, name=name, day=day, tz=tz, value=before + by, unit=None, source=source)


def totals(session: Session, area: str, first: date, last: date, tz: ZoneInfo) -> dict[str, float]:
    """name -> everything counted in those days."""
    begin, end = _window(first, last, tz)
    rows = session.execute(
        select(_metrics.c.name, func.sum(_metrics.c.value))
        .where(_metrics.c.area == area, _metrics.c.occurred_at >= begin, _metrics.c.occurred_at < end)
        .group_by(_metrics.c.name)
    )
    return {str(name): float(total) for name, total in rows}


def clear(session: Session, area: str, starting: str = "") -> None:
    """Forget an area's numbers, or those whose name starts like that."""
    session.execute(
        delete(_metrics).where(_metrics.c.area == area, _metrics.c.name.startswith(starting, autoescape=True))
    )


def daily(session: Session, first: date, last: date, tz: ZoneInfo) -> Daily:
    begin, end = _window(first, last, tz)
    found: Daily = defaultdict(dict)
    rows = session.execute(
        select(_metrics.c.area, _metrics.c.name, _day(_metrics.c.occurred_at, tz), _metrics.c.value)
        .where(_metrics.c.occurred_at >= begin, _metrics.c.occurred_at < end)
        .order_by(_metrics.c.occurred_at)
    )
    for area, name, day, value in rows:
        found[(area, name)][day] = float(value)
    return found


def daily_usage(session: Session, first: date, last: date, tz: ZoneInfo) -> dict[str, dict[date, float]]:
    """messages (from Zach), reply_seconds (mean) and memories (kept), by day."""
    begin, end = _window(first, last, tz)
    said = _day(_messages.c.created_at, tz)
    in_window = (_messages.c.created_at >= begin, _messages.c.created_at < end)
    messages = session.execute(select(said, func.count()).where(*in_window, _messages.c.role == "user").group_by(said))
    replies = session.execute(
        select(said, func.avg(_messages.c.latency_ms) / 1000)
        .where(*in_window, _messages.c.latency_ms.is_not(None))
        .group_by(said)
    )
    kept_on = _day(_memories.c.created_at, tz)
    memories = session.execute(
        select(kept_on, func.count())
        .where(_memories.c.created_at >= begin, _memories.c.created_at < end)
        .group_by(kept_on)
    )
    return {
        "messages": {d: float(n) for d, n in messages},
        "reply_seconds": {d: float(s) for d, s in replies},
        "memories": {d: float(n) for d, n in memories},
    }
