"""Steps, active minutes, sleep, resting heart rate, running and VO2 max from the watch, for the Stats page."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.integrations.garmin import (
    GROUP,
    METERS_PER_MILE,
    Garmin,
    active_minutes,
    resting_heart_rate,
    slept_hours,
    steps,
    whatever_answers,
)
from thea_agent.stats.collectors.base import DAYS, Collector, Found

FIRST_DAYS = 31  # so the page isn't empty on day one; the most Garmin gives of sleep at once
EVERY = timedelta(minutes=55)  # syncs run every 15 min; Garmin has limits it doesn't publish


class GarminNumbers(Collector):
    group = GROUP
    needs_connection = False
    source = "garmin"
    days_back = FIRST_DAYS

    def __init__(self, garmin: Garmin, session_factory: sessionmaker[Session]) -> None:
        super().__init__(session_factory)
        self._garmin = garmin
        self._read_at: datetime | None = None

    @property
    def configured(self) -> bool:
        return self._garmin.configured

    async def run(self, now: datetime) -> None:
        if self._read_at is None or now - self._read_at >= EVERY:
            await super().run(now)

    async def measure(self, days: list[date], now: datetime, tz: ZoneInfo) -> Found:
        first, last = days[0], days[-1]
        summaries, nights, vo2, runs = await whatever_answers(
            self._garmin.summaries(first, last),
            self._garmin.sleep(first, last),
            self._garmin.vo2_max(first, last),
            self._garmin.activities(first, last, runs_only=True),
        )
        miles: dict[date, float] = defaultdict(float)
        for run in runs:
            miles[date.fromisoformat(run["startTimeLocal"][:10])] += float(run.get("distance") or 0) / METERS_PER_MILE
        worn = {d: s for d, s in summaries.items() if steps(s)}
        found: Found = {
            ("activity", "steps", None): {d: steps(s) for d, s in worn.items()},
            ("activity", "exercise_minutes", "min"): {d: active_minutes(s) for d, s in worn.items()},
            ("activity", "running_miles", "mi"): {d: round(m, 2) for d, m in miles.items()},
            ("sleep", "hours", "h"): {d: slept_hours(n) for d, n in nights.items()},
            ("body", "resting_heart_rate", "bpm"): {d: resting_heart_rate(s) for d, s in worn.items()},
            ("body", "vo2_max", None): vo2,
        }
        self._read_at, self.days_back = now, DAYS
        return found
