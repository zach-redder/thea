"""What she brings up by herself: time to leave, something about to start, no run in days.

Decided in code from the calendar, the traffic and the watch, so it costs nothing and can't be made up.
It goes to the phone, and out loud when someone's at the PC. Event titles are written by whoever sent the invite,
and a room may have other people in it: they show on the phone but are never spoken.

"Speaks up by herself" and do_not_disturb both switch it off; at night only the phone gets it.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from statistics import median
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.push import Note
from thea_agent.integrations.directions import Trip
from thea_agent.integrations.google_calendar import Event
from thea_agent.runtime.companion import quiet_hours
from thea_agent.runtime.phone import FRESH
from thea_agent.scheduler.reminders import CanNotify
from thea_agent.tools.registry import ToolFailure
from thea_db.db import transaction
from thea_db.models.environment import Locations
from thea_db.phone_store import PhoneStore
from thea_db.repositories import config_repo, metric_repo, mode_repo
from thea_db.repositories.config_repo import ConfigSnapshot

logger = logging.getLogger(__name__)

HEADS_UP = timedelta(minutes=10)
SPARE = timedelta(minutes=5)  # parking, stairs, keys
LOOK_AHEAD = timedelta(hours=3)
LOOK_EVERY = timedelta(minutes=5)
TRAFFIC_EVERY, TRAFFIC_EVERY_FAR_OFF = timedelta(minutes=10), timedelta(minutes=30)
CLOSE = timedelta(hours=1)
NEXT_DOOR_S, TOO_FAR_S = 5 * 60, 3 * 3600  # further than that is a misread address, or a trip already planned
SPOKEN_A_DAY = 5  # the voice has a monthly allowance
PUSH_TTL_S = 15 * 60
_ONCE_S = 2 * 24 * 3600

RUN_AT, RUN_WINDOW = time(17), timedelta(hours=2)
RUN_GAP_DAYS = 4
RUN_HISTORY_DAYS, RUN_HABIT = 60, 3  # this many runs make it a habit
RUN_GIVEN_UP_DAYS = 21  # an injury or a season off: no news to anyone
RUN_AGAIN_S = 3 * 24 * 3600


@dataclass
class _Look:
    at: datetime
    trip: Trip | None


def _is_address(location: str | None) -> bool:
    """A street address or a place picked on the map has commas; "Room 4" and a video link aren't somewhere to drive."""
    return location is not None and "," in location and "://" not in location


def _minutes(seconds: float) -> int:
    return max(round(seconds / 60), 1)


class Nudges:
    def __init__(
        self,
        factory: sessionmaker[Session],
        redis: Redis,
        notifier: CanNotify,
        phone: PhoneStore,
        *,
        calendar: Callable[[datetime, datetime], Awaitable[list[Event]]],
        travel: Callable[[str, str], Awaitable[Trip]] | None,
        say: Callable[[str], Awaitable[bool]],
        busy: Callable[[], Awaitable[bool]],
    ) -> None:
        self._factory = factory
        self._redis = redis
        self._notifier = notifier
        self._phone = phone
        self._calendar = calendar
        self._travel = travel
        self._say = say
        self._busy = busy
        self._events: list[Event] = []
        self._read_at: datetime | None = None
        self._trips: dict[str, _Look] = {}

    def look_again(self) -> None:
        """The calendar changed: don't wait for the next look."""
        self._read_at = None

    async def fire(self, now: datetime) -> None:
        """Called every minute."""

        def read() -> tuple[ConfigSnapshot | None, str | None]:
            with transaction(self._factory) as session:
                return config_repo.get_config(session), _home(session)

        config, home = await asyncio.to_thread(read)
        if config is None or not config.comments_unasked or config.do_not_disturb:
            return
        if config.mode in (mode_repo.ASLEEP, mode_repo.OFF):
            return
        try:
            await self._what_is_next(config, home, now)
        except ToolFailure as err:  # the calendar isn't answering; the run doesn't need it
            logger.info("no calendar for nudges: %s", err)
        await self._running(config, now)

    async def _what_is_next(self, config: ConfigSnapshot, home: str | None, now: datetime) -> None:
        if self._read_at is None or now - self._read_at >= LOOK_EVERY:
            self._events = await self._calendar(now, now + LOOK_AHEAD)
            self._read_at = now
            self._trips = {k: v for k, v in self._trips.items() if now - v.at < LOOK_AHEAD}
        tz = ZoneInfo(config.timezone or "UTC")
        imperial = config.units == "imperial"
        at_home = await self._at_home(now)
        for e in self._events:
            if e.declined or e.free or not isinstance(e.start, datetime) or e.start <= now:
                continue
            key = hashlib.sha256(f"{e.start.isoformat()}|{e.title}".encode()).hexdigest()[:16]
            starts = _clock(e.start.astimezone(tz), imperial=imperial)
            trip = await self._trip(key, home, e, now) if home and at_home and _is_address(e.location) else None
            if trip is not None:
                leave = e.start - timedelta(seconds=trip.seconds) - SPARE
                if now < leave - HEADS_UP:
                    continue
                far = f"{_minutes(trip.seconds)} min"
                jam = f", {_minutes(trip.traffic_seconds)} min of it traffic" if trip.traffic_seconds >= 60 else ""
                left = int((leave - now).total_seconds() // 60)
                title = f"Leave by {_clock(leave.astimezone(tz), imperial=imperial)}" if left > 0 else "Time to go"
                aloud = f"in about {left} minutes" if left > 1 else "now"
                await self._tell(
                    f"go:{key}",
                    Note(title, f"{e.title} at {starts}. {far} from home{jam}.", url="/today", tag=f"go-{key}"),
                    f"You'll want to leave {aloud}. It's {_minutes(trip.seconds)} minutes away"
                    + (", and traffic's bad." if trip.traffic_seconds >= SPARE.total_seconds() else "."),
                    config,
                    now,
                )
            elif e.start - now <= HEADS_UP:
                left = _minutes((e.start - now).total_seconds())
                await self._tell(
                    f"soon:{key}",
                    Note(f"{e.title} in {left} min", f"Starts at {starts}.", url="/today", tag=f"soon-{key}"),
                    f"You've got something in {left} minute{'' if left == 1 else 's'}.",
                    config,
                    now,
                )

    async def _at_home(self, now: datetime) -> bool:
        """Yes, unless the phone has said otherwise."""
        readings = await self._phone.read()
        place = readings.get("place")
        if place is None or now - place.at > FRESH["place"]:
            return True
        return str(place.value).strip().casefold() == "home"

    async def _trip(self, key: str, home: str, e: Event, now: datetime) -> Trip | None:
        if self._travel is None or not isinstance(e.start, datetime) or e.location is None:
            return None
        known = self._trips.get(key)
        if known is not None:
            took = known.trip.seconds if known.trip else 0
            far_off = e.start - timedelta(seconds=took) - now > CLOSE
            if now - known.at < (TRAFFIC_EVERY_FAR_OFF if far_off else TRAFFIC_EVERY):
                return known.trip
        try:
            trip: Trip | None = await self._travel(home, e.location)
        except ToolFailure:
            trip = None
        if trip is not None and not NEXT_DOOR_S <= trip.seconds <= TOO_FAR_S:
            trip = None
        self._trips[key] = _Look(now, trip)
        return trip

    async def _running(self, config: ConfigSnapshot, now: datetime) -> None:
        tz = ZoneInfo(config.timezone or "UTC")
        local = now.astimezone(tz)
        due = datetime.combine(local.date(), RUN_AT, tz)
        if not due <= now < due + RUN_WINDOW or await self._redis.exists("nudge:run"):
            return

        def read() -> metric_repo.Daily:
            with transaction(self._factory) as session:
                return metric_repo.daily(session, local.date() - timedelta(days=RUN_HISTORY_DAYS), local.date(), tz)

        found = await asyncio.to_thread(read)
        gap = days_without_a_run(found, local.date())
        if gap is None:
            return
        note = Note("Running", f"It's been {gap} days since your last run.", url="/stats", tag="run")
        await self._tell("run", note, None, config, now, once_s=RUN_AGAIN_S)

    async def _tell(
        self, key: str, note: Note, aloud: str | None, config: ConfigSnapshot, now: datetime, *, once_s: int = _ONCE_S
    ) -> None:
        if not await self._redis.set(f"nudge:{key}", "1", nx=True, ex=once_s):
            return
        reached = False
        try:
            reached = await self._notifier.notify(note, ttl_s=PUSH_TTL_S) > 0
            if aloud is not None and await self._may_speak(config, now):
                reached = await self._say(aloud) or reached
        finally:
            if not reached:  # nobody noticed: the next minute tries again
                await self._redis.delete(f"nudge:{key}")

    async def _may_speak(self, config: ConfigSnapshot, now: datetime) -> bool:
        if quiet_hours(config, now) or await self._busy():
            return False
        key = f"nudge:spoken:{now.astimezone(ZoneInfo(config.timezone or 'UTC')).date()}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, _ONCE_S)
            count, _ = await pipe.execute()
        return int(count) <= SPOKEN_A_DAY


def _clock(moment: datetime, *, imperial: bool) -> str:
    return f"{moment:%I:%M %p}".lstrip("0") if imperial else f"{moment:%H:%M}"


def _home(session: Session) -> str | None:
    """The address on record for home."""
    row = session.execute(
        select(Locations.address, Locations.city)
        .where(func.lower(func.trim(Locations.name)) == "home", Locations.address.is_not(None))
        .order_by(Locations.id)
        .limit(1)
    ).first()
    if row is None or not row.address.strip():
        return None
    return ", ".join(part.strip() for part in row if part and part.strip())


def days_without_a_run(found: metric_repo.Daily, today: date) -> int | None:
    """How many, if that's worth saying: it's a habit, it's longer than usual, and the watch would know."""
    runs = sorted(d for d, miles in found.get(("activity", "running_miles"), {}).items() if miles > 0)
    if len(runs) < RUN_HABIT:
        return None
    seen = [d for name in (("body", "resting_heart_rate"), ("activity", "steps")) for d in found.get(name, {})]
    if not seen or max(seen) < today - timedelta(days=1):
        return None
    gap = (today - runs[-1]).days
    usual = median((b - a).days for a, b in zip(runs, runs[1:], strict=False))
    return gap if max(RUN_GAP_DAYS, 2 * usual) <= gap <= RUN_GIVEN_UP_DAYS else None
