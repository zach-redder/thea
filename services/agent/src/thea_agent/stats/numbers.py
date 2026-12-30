"""Every number on the Stats page. StatsBook serves the dashboard and get_stats, so they can't disagree.

Health and account numbers come from stats.metrics (one per day). Habits and THEA's own usage are
counted from their tables when asked, so there's no copy to fall out of step.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.stats.habits import zone
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import habit_repo, metric_repo

GROUP = "get_stats"
PHONE = "phone"
DEFAULT_DAYS, MAX_DAYS = 7, 365
DAILY_LINES_UP_TO = 31  # she gets the day-by-day only for short ranges


class Area(StrEnum):
    SLEEP = "sleep"
    ACTIVITY = "activity"
    BODY = "body"
    HABITS = "habits"
    CALENDAR = "calendar"
    GITHUB = "github"
    THEA = "thea"


@dataclass(frozen=True)
class Measure:
    area: Area
    name: str
    label: str
    unit: str | None
    how: Literal["average", "total", "latest"]  # how a period becomes one number
    accepts: tuple[float, float] | None = None  # sane range when the phone sends it; None = it can't
    counted: bool = False  # a day without rows is a real zero, not a gap


MEASURES = (
    Measure(Area.SLEEP, "hours", "Sleep", "h", "average", (0, 24)),
    Measure(Area.ACTIVITY, "steps", "Steps", None, "average", (0, 200_000)),
    Measure(Area.ACTIVITY, "exercise_minutes", "Exercise", "min", "total", (0, 1440)),
    Measure(Area.ACTIVITY, "running_miles", "Running", "mi", "total", counted=True),
    Measure(Area.BODY, "weight", "Weight", None, "latest", (1, 1500)),  # in whichever unit he keeps it
    Measure(Area.BODY, "resting_heart_rate", "Resting heart rate", "bpm", "average", (20, 250)),
    Measure(Area.BODY, "vo2_max", "VO2 max", None, "latest"),
    Measure(Area.HABITS, "done", "Habits done", None, "total", counted=True),
    Measure(Area.CALENDAR, "scheduled_hours", "Scheduled time", "h", "total"),
    Measure(Area.GITHUB, "contributions", "GitHub contributions", None, "total"),
    Measure(Area.THEA, "messages", "Messages to THEA", None, "total", counted=True),
    Measure(Area.THEA, "memories", "Memories kept", None, "total", counted=True),
    Measure(Area.THEA, "reply_seconds", "THEA's reply time", "s", "average"),
)
_BY_KEY = {(m.area.value, m.name): m for m in MEASURES}


@dataclass(frozen=True)
class Sample:
    area: str
    name: str
    value: float
    day: date | None = None


@dataclass(frozen=True)
class Series:
    measure: Measure
    points: list[tuple[date, float | None]]  # oldest first, ending today
    value: float
    previous: float | None  # the same number for the period before; None without data


def _headline(measure: Measure, by_day: dict[date, float], first: date, last: date) -> float | None:
    values = [v for d, v in sorted(by_day.items()) if first <= d <= last]
    if not values:
        return None
    if measure.how == "latest":
        return round(values[-1], 2)
    total = sum(values)
    return round(total if measure.how == "total" else total / len(values), 2)


class StatsBook:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._factory = session_factory

    async def series(self, days: int, now: datetime, area: Area | None = None) -> list[Series]:
        """Every measure (of the area) with data in the last `days` days, today included."""

        def run() -> list[Series]:
            with transaction(self._factory) as session:
                tz = zone(session)
                today = now.astimezone(tz).date()
                first, before = today - timedelta(days=days - 1), today - timedelta(days=2 * days - 1)
                found = metric_repo.daily(session, before, today, tz)
                found[(Area.HABITS, "done")] = habit_repo.daily_done(session, before, today)
                for name, by_day in metric_repo.daily_usage(session, before, today, tz).items():
                    found[(Area.THEA, name)] = by_day
            out = []
            for m in MEASURES:
                by_day = found.get((m.area.value, m.name), {})
                value = _headline(m, by_day, first, today)
                if value is None or (area is not None and m.area != area):
                    continue
                window = [first + timedelta(days=n) for n in range(days)]
                points = [(d, by_day.get(d, 0.0 if m.counted else None)) for d in window]
                out.append(Series(m, points, value, _headline(m, by_day, before, first - timedelta(days=1))))
            return out

        return await asyncio.to_thread(run)

    async def log(self, samples: Sequence[Sample], now: datetime) -> int:
        """Numbers sent from the phone. All of them or none."""

        def run() -> None:
            with transaction(self._factory) as session:
                tz = zone(session)
                today = now.astimezone(tz).date()
                for s in samples:
                    m = _BY_KEY.get((s.area, s.name))
                    if m is None or m.accepts is None:
                        known = ", ".join(f"{k.area.value}/{k.name}" for k in MEASURES if k.accepts)
                        raise ToolFailure(f"{s.area}/{s.name} isn't something to send. These are: {known}.")
                    low, high = m.accepts
                    if not low <= s.value <= high:
                        raise ToolFailure(f"{m.label} should be between {low:g} and {high:g}.")
                    day = s.day or today
                    if not today - timedelta(days=MAX_DAYS) <= day <= today:
                        raise ToolFailure("The day has to be within the last year, and not in the future.")
                    metric_repo.put(
                        session, area=s.area, name=s.name, day=day, tz=tz, value=s.value, unit=m.unit, source=PHONE
                    )

        await asyncio.to_thread(run)
        return len(samples)


def _amount(measure: Measure, value: float) -> str:
    return f"{value:.10g}" + (f" {measure.unit}" if measure.unit else "")


def _describe(s: Series, daily: bool) -> str:
    m, days = s.measure, len(s.points)
    text = f"{m.label}: {m.how} {_amount(m, s.value)}"
    if s.previous is not None:
        text += f" ({_amount(m, s.previous)} the {days} days before)"
    known = [(d, v) for d, v in s.points if v is not None]
    if len(known) < days:
        text += f"; {len(known)} of {days} days have data"
    if daily:
        text += "\n  " + ", ".join(f"{d.isoformat()}: {v:.10g}" for d, v in known)
    return text


def stats_tool(book: StatsBook) -> ToolSpec:
    async def read(args: dict[str, Any], ctx: ToolContext) -> str:
        area = Area(args["area"]) if args.get("area") else None
        days = int(args.get("days") or DEFAULT_DAYS)
        found = await book.series(days, ctx.now, area)
        if not found:
            return f"Nothing recorded{f' for {area.value}' if area else ''} in the last {days} days."
        daily = area is not None and days <= DAILY_LINES_UP_TO
        return f"Last {days} days, today included:\n" + "\n".join(_describe(s, daily) for s in found)

    return ToolSpec(
        name="get_stats",
        outside=False,
        group=GROUP,
        description=(
            "Zach's own numbers, the same ones his Stats page shows: sleep, activity, body, habits, "
            "scheduled time, GitHub, and use of THEA. Name an area for day-by-day values. "
            "A night's sleep counts for the day he woke up."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "area": {"type": "string", "enum": [a.value for a in Area], "description": "Default all."},
                "days": {"type": "integer", "minimum": 1, "maximum": MAX_DAYS, "description": "Default 7."},
            },
        },
        handler=read,
        activity="Checking your numbers",
    )
