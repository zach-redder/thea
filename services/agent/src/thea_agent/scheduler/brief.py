"""The morning brief: one notification a day, at the time Zach chose (thea.config.morning_brief_at).

Put together in code from what the Today page shows, so it costs nothing and can't make anything up.
Like a reminder it was asked for, so do_not_disturb doesn't stop it; being asleep or off does, and then
it comes when she's woken, unless the morning has gone.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.push import Note
from thea_agent.scheduler.reminders import CanNotify
from thea_agent.stats.today import AgendaItem, Today
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo
from thea_db.repositories.config_repo import ConfigSnapshot

WINDOW = timedelta(hours=2)  # a computer started late still brings it, but not at noon
PUSH_TTL_S = int(WINDOW.total_seconds())
_SENT_TTL_S = 2 * 24 * 3600


class CanTellToday(Protocol):
    async def read(self, now: datetime) -> Today: ...


def _clock(moment: datetime, *, imperial: bool) -> str:
    return f"{moment:%I:%M %p}".lstrip("0") if imperial else f"{moment:%H:%M}"


def _plans(items: list[AgendaItem], tz: ZoneInfo, *, imperial: bool) -> str:
    if not items:
        return "Nothing on the calendar."
    timed = [i for i in items if isinstance(i.start, datetime)]
    first = timed[0] if timed else items[0]
    at = f" at {_clock(first.start.astimezone(tz), imperial=imperial)}" if isinstance(first.start, datetime) else ""
    more = f", and {len(items) - 1} more" if len(items) > 1 else ""
    return f"{first.title}{at}{more}."


def words(day: Today, *, imperial: bool) -> str:
    """What has a time comes first: the end is what a phone cuts off."""
    parts: list[str] = []
    if day.agenda.state == "ok":
        parts.append(_plans(day.agenda.items, ZoneInfo(day.timezone), imperial=imperial))
    elif day.agenda.state == "unavailable":
        parts.append("I couldn't read your calendar.")
    if day.reminders:
        more = f" and {len(day.reminders) - 1} more" if len(day.reminders) > 1 else ""
        parts.append(f"Don't forget: {day.reminders[0].text}{more}.")
    if day.tasks:
        first = day.tasks[0].title
        many = f"{len(day.tasks)} tasks for today, first {first}."
        parts.append(many if len(day.tasks) > 1 else f"One task for today: {first}.")
    if due := sum(1 for h in day.habits if h.stats.due and not h.stats.today):
        parts.append(f"{due} {'habit' if due == 1 else 'habits'} to do.")
    parts += day.news[:1]
    return " ".join(parts) or "Nothing needs you today."


class MorningBrief:
    def __init__(self, today: CanTellToday, notifier: CanNotify, factory: sessionmaker[Session], redis: Redis) -> None:
        self._today = today
        self._notifier = notifier
        self._factory = factory
        self._redis = redis

    async def at(self) -> time | None:
        config = await self._config()
        return config.morning_brief_at if config else None

    async def set(self, at: time | None) -> None:
        def run() -> None:
            with transaction(self._factory) as session:
                config_repo.set_morning_brief(session, at)

        await asyncio.to_thread(run)

    async def _config(self) -> ConfigSnapshot | None:
        def read() -> ConfigSnapshot | None:
            with transaction(self._factory) as session:
                return config_repo.get_config(session)

        return await asyncio.to_thread(read)

    async def fire(self, now: datetime) -> None:
        """Called every minute; sends at most once a day."""
        config = await self._config()
        if config is None or config.morning_brief_at is None or config.mode in (mode_repo.ASLEEP, mode_repo.OFF):
            return
        tz = ZoneInfo(config.timezone or "UTC")
        local = now.astimezone(tz)
        due = datetime.combine(local.date(), config.morning_brief_at, tz)
        if not due <= now < due + WINDOW:
            return
        sent = f"brief:{local.date()}"
        if not await self._redis.set(sent, "1", nx=True, ex=_SENT_TTL_S):
            return
        reached = 0
        try:
            text = words(await self._today.read(now), imperial=config.units == "imperial")
            note = Note("Good morning", text, url="/today", tag="morning-brief")
            reached = await self._notifier.notify(note, ttl_s=PUSH_TTL_S)
        finally:
            if not reached:  # nobody saw it: the next minute tries again
                await self._redis.delete(sent)
