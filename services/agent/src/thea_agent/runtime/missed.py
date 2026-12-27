"""What happened while he was away, for catchup.py: jobs, reminders, the calendar, mail from people, lost accounts."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from thea_agent.integrations.gmail import letter
from thea_agent.integrations.google_calendar import Event
from thea_agent.integrations.home_assistant import Device
from thea_agent.runtime.jobs import Job

logger = logging.getLogger(__name__)

EACH_S = 2.0  # one that's slow to answer is left out: he's standing there
SOON = timedelta(hours=4)
MAX_LETTERS, MAX_REPORT = 5, 160


class Lights(Protocol):
    async def devices(self) -> list[Device]: ...
    async def act(self, ids: Sequence[str], action: str, data: dict[str, Any], *, secure: bool) -> list[Device]: ...


def _at(moment: datetime, tz: ZoneInfo, *, imperial: bool) -> str:
    local = moment.astimezone(tz)
    return f"{local:%I:%M %p}".lstrip("0") if imperial else f"{local:%H:%M}"


async def missed(
    since: datetime,
    now: datetime,
    *,
    timezone: str,
    imperial: bool,
    jobs: Sequence[Job],
    reminders: Callable[[], Awaitable[Sequence[tuple[str, datetime]]]],
    events: Callable[[datetime, datetime], Awaitable[Sequence[Event]]],
    mail: Callable[[datetime], Awaitable[Sequence[dict[str, Any]]]],
    broken: Callable[[], Awaitable[Sequence[str]]],
) -> list[str]:
    tz = ZoneInfo(timezone)

    def at(moment: datetime) -> str:
        return _at(moment, tz, imperial=imperial)

    async def finished() -> list[str]:
        lines = []
        for job in jobs:
            if job.private or job.ended_at is None or job.ended_at < since:
                continue
            if job.state == "done":
                lines.append(f"You finished a job for them, {job.title}: {job.report[:MAX_REPORT]}")
            elif job.state == "failed":
                lines.append(f"A job for them didn't work out: {job.title}")
        return lines

    async def due() -> list[str]:
        return [f"Reminder that came due at {at(t)}: {text}" for text, t in await reminders() if since <= t <= now]

    async def calendar() -> list[str]:
        lines = []
        for event in await events(since, now + SOON):
            if event.declined or not isinstance(event.start, datetime) or not since <= event.start <= now + SOON:
                continue
            when = "Was on the calendar" if event.start <= now else "Coming up today"
            lines.append(f"{when} at {at(event.start)}: {event.title}")
        return lines

    async def letters() -> list[str]:
        found = [written for m in await mail(since) if (written := letter(m)) is not None]
        return [f"New email from {w.name or 'someone'}: {w.subject}" for w in found[:MAX_LETTERS]]

    async def signed_out() -> list[str]:
        return [f"{name} signed itself out and needs signing in again." for name in await broken()]

    async def one(name: str, look: Callable[[], Awaitable[list[str]]]) -> list[str]:
        try:
            async with asyncio.timeout(EACH_S):
                return await look()
        except Exception as err:  # right after waking, half of the internet may not be back yet
            logger.warning("left out %s of what was missed (%s)", name, type(err).__name__)
            return []

    parts = await asyncio.gather(
        one("jobs", finished),
        one("reminders", due),
        one("accounts", signed_out),
        one("the calendar", calendar),
        one("mail", letters),
    )
    return [line for part in parts for line in part]


def on_the_calendar(events: Sequence[Event], timezone: str) -> list[str]:
    tz = ZoneInfo(timezone)
    lines = []
    for event in events:
        if event.declined:
            continue
        timed = isinstance(event.start, datetime)
        day = event.start.astimezone(tz) if isinstance(event.start, datetime) else event.start
        when = f"{day:%A} {day.day} {day:%B}" + (f" at {day:%H:%M}" if timed else ", all day")
        lines.append(f"{when}: {event.title}")
    return lines


async def bring_up_lights(house: Lights, percent: int) -> None:
    """Nothing if one is on already: then the light is as he wants it."""
    lights = [d for d in await house.devices() if d.domain == "light"]
    off = [d.id for d in lights if d.state == "off"]
    if off and all(d.state != "on" for d in lights):
        await house.act(off, "turn_on", {"brightness_pct": percent}, secure=False)
