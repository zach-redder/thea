"""Hours a day with something on the calendar."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.integrations.google_calendar import GROUP, MAX_EVENTS, Event, GoogleCalendar
from thea_agent.stats.collectors.base import Collector


def busy_hours(events: list[Event], begin: datetime, end: datetime) -> float:
    """Time covered by timed events he hasn't declined; overlapping ones count once."""
    spans = sorted(
        (max(e.start, begin), min(e.end, end))
        for e in events
        if isinstance(e.start, datetime) and isinstance(e.end, datetime) and not e.declined
    )
    total, covered = timedelta(), begin
    for start, stop in spans:
        start = max(start, covered)
        if stop > start:
            total += stop - start
            covered = stop
    return round(total.total_seconds() / 3600, 2)


class CalendarLoad(Collector):
    group = GROUP
    needs_connection = True
    area, name, unit = "calendar", "scheduled_hours", "h"

    def __init__(self, calendar: GoogleCalendar, session_factory: sessionmaker[Session]) -> None:
        super().__init__(session_factory)
        self._calendar = calendar

    async def collect(self, days: list[date], now: datetime, tz: ZoneInfo) -> Mapping[date, float]:
        found = {}
        for day in days:  # a day at a time: a busy week could overflow the calendar's page limit
            begin = datetime.combine(day, time(), tz)
            end = datetime.combine(day + timedelta(days=1), time(), tz)
            events = await self._calendar.events(begin, end)
            if len(events) <= MAX_EVENTS:
                found[day] = busy_hours(events, begin, end)
        return found
