"""The numbers behind the dashboard and THEA's own answers: pure functions, so both always agree.

Habit rules: `done` counts, `skipped` is an excuse (neither adds to a streak nor breaks it), `missed`
or silence breaks it. Today, and this week for weekly targets, is still open until it's over.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

DONE, SKIPPED, MISSED = "done", "skipped", "missed"
RECENT_DAYS = 14
_DAY = timedelta(days=1)
_NAMED_DAYS = {
    "daily": range(7),
    "every day": range(7),
    "everyday": range(7),
    "weekdays": range(5),
    "weekends": range(5, 7),
}
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_TIMES_A_WEEK = re.compile(r"([1-6])\s*(?:x|times?)\s*(?:a|per)?\s*week(?:ly)?")
_DAY_NAME = re.compile(r"(mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?s?")


@dataclass(frozen=True)
class Schedule:
    weekdays: frozenset[int] | None = None  # 0 = Monday
    per_week: int | None = None  # any N days of the week

    @property
    def scheduled(self) -> bool:
        return self.weekdays is not None or self.per_week is not None


def parse_frequency(text: str | None) -> Schedule:
    """identity.routines.frequency is free text; anything unrecognized means "whenever": never due, no streak."""
    said = " ".join((text or "").lower().split())
    if said in _NAMED_DAYS:
        return Schedule(weekdays=frozenset(_NAMED_DAYS[said]))
    if said in ("weekly", "once a week"):
        return Schedule(per_week=1)
    if times := _TIMES_A_WEEK.fullmatch(said):
        return Schedule(per_week=int(times.group(1)))
    names = [n for n in re.split(r"[,\s]+(?:and\s+)?", said) if n]
    if names and all(_DAY_NAME.fullmatch(n) for n in names):
        return Schedule(weekdays=frozenset(_WEEKDAYS.index(n[:3]) for n in names))
    return Schedule()


@dataclass(frozen=True)
class DayMark:
    day: date
    status: str | None
    due: bool


@dataclass(frozen=True)
class HabitStats:
    due: bool  # today is one of its days (or this week's target was still open this morning)
    today: str | None
    streak: int
    best: int
    unit: Literal["day", "week"]
    done_30: int
    recent: list[DayMark]


def _streaks(schedule: Schedule, logs: Mapping[date, str], today: date) -> tuple[int, int]:
    """(current, best)."""
    run = best = 0
    first = min((d for d in logs if d <= today), default=None)
    if first is None:
        return 0, 0
    if schedule.weekdays is not None:
        day = first
        while day <= today:
            status = logs.get(day)
            if day.weekday() in schedule.weekdays:
                if status == DONE:
                    run += 1
                elif status != SKIPPED and not (day == today and status is None):
                    run = 0
            best = max(best, run)
            day += _DAY
    elif schedule.per_week is not None:
        week = first - first.weekday() * _DAY
        while week <= today:
            marks = [logs.get(week + n * _DAY) for n in range(7)]
            if marks.count(DONE) >= schedule.per_week:
                run += 1
            elif SKIPPED not in marks and week + 7 * _DAY <= today:
                run = 0
            best = max(best, run)
            week += 7 * _DAY
    return run, best


def habit_stats(schedule: Schedule, logs: Mapping[date, str], today: date) -> HabitStats:
    def due_on(day: date) -> bool:
        if schedule.weekdays is not None:
            return day.weekday() in schedule.weekdays
        if schedule.per_week is not None:
            earlier = sum(logs.get(day - n * _DAY) == DONE for n in range(1, day.weekday() + 1))
            return earlier < schedule.per_week
        return False

    streak, best = _streaks(schedule, logs, today)
    window = [today - n * _DAY for n in range(RECENT_DAYS - 1, -1, -1)]
    return HabitStats(
        due=due_on(today),
        today=logs.get(today),
        streak=streak,
        best=best,
        unit="week" if schedule.per_week is not None else "day",
        done_30=sum(logs.get(today - n * _DAY) == DONE for n in range(30)),
        recent=[DayMark(d, logs.get(d), due_on(d)) for d in window],
    )
