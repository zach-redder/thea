"""The Today page: agenda, habits and account news for the current local day."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.focus.tasks import Task, TaskBook
from thea_agent.integrations.google_calendar import GROUP, GoogleCalendar
from thea_agent.runtime.loop import news_lines
from thea_agent.scheduler.reminders import ReminderBook
from thea_agent.stats.habits import Habit, HabitBook, zone
from thea_agent.tools.registry import ToolFailure
from thea_db.awareness_store import AwarenessStore
from thea_db.db import transaction
from thea_db.repositories import tool_repo
from thea_db.repositories.reminder_repo import Reminder

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AgendaItem:
    title: str
    start: datetime | date  # a plain date means all day
    end: datetime | date
    all_day: bool
    location: str | None


@dataclass(frozen=True)
class Agenda:
    state: Literal["ok", "not_connected", "unavailable"]  # an empty day and a broken calendar must look different
    items: list[AgendaItem] = field(default_factory=list)


@dataclass(frozen=True)
class Today:
    date: date
    timezone: str
    agenda: Agenda
    habits: list[Habit]
    news: list[str]
    reminders: list[Reminder]  # due by midnight, or overdue
    tasks: list[Task] = field(default_factory=list)  # still to do today, the most pressing first


async def agenda(
    calendar: GoogleCalendar, session_factory: sessionmaker[Session], now: datetime, tz: ZoneInfo
) -> Agenda:
    def connected() -> bool:
        with transaction(session_factory) as session:
            group = tool_repo.tool_groups(session).get(GROUP)
        return group is not None and group.enabled and group.connected

    if not await asyncio.to_thread(connected):
        return Agenda("not_connected")
    today = now.astimezone(tz).date()
    midnight, next_midnight = (datetime.combine(today + timedelta(days=n), time(), tz) for n in (0, 1))
    try:
        events = await calendar.events(midnight, next_midnight)
    except ToolFailure:
        return Agenda("unavailable")
    return Agenda(
        "ok",
        [
            AgendaItem(e.title, e.start, e.end, not isinstance(e.start, datetime), e.location)
            for e in events
            if not e.declined
        ],
    )


class TodayView:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        calendar: GoogleCalendar,
        habits: HabitBook,
        awareness: AwarenessStore,
        reminders: ReminderBook,
        tasks: TaskBook,
    ) -> None:
        self._factory = session_factory
        self._calendar = calendar
        self._habits = habits
        self._awareness = awareness
        self._reminders = reminders
        self._tasks = tasks

    async def _news(self) -> list[str]:
        def groups() -> dict[str, tool_repo.ToolGroup]:
            with transaction(self._factory) as session:
                return tool_repo.tool_groups(session)

        switched = await asyncio.to_thread(groups)
        items = [a for a in await self._awareness.current() if a.source != "calendar"]  # the agenda shows those
        return list(news_lines(items, switched))

    async def read(self, now: datetime) -> Today:
        def timezone() -> ZoneInfo:
            with transaction(self._factory) as session:
                return zone(session)

        tz = await asyncio.to_thread(timezone)
        plan, habits, news, reminders, tasks = await asyncio.gather(
            agenda(self._calendar, self._factory, now, tz),
            self._habits.all(now),
            self._news(),
            self._reminders.open(),
            self._tasks.open(now),
        )
        shown = [h for h in habits if h.stats.due or h.stats.today]
        today = now.astimezone(tz).date()
        due = [r for r in reminders if r.due_at.astimezone(tz).date() <= today]
        return Today(today, tz.key, plan, shown, news, due, [t for t in tasks if t.pressing])
