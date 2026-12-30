"""What Zach does at about the same time on most days, learned from what they had her do (ADR 0034).

The same thing on three days of the last two weeks, within three quarters of an hour of now, is a routine. Then she
asks: "You usually put on lofi about now. Want me to?" It goes the way of every offer (offers.py): a yes or no, spoken
or tapped, once a day, and three in a row that weren't taken end it.

Only what's harmless and hers to repeat counts: a protocol, music, a lamp, an app. Going to bed is learned from when
he puts her to sleep, and asked about most of an hour ahead, as an offer to wind down. No model is involved.
"""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo

from thea_agent.runtime import switches
from thea_agent.runtime.companion import Companion
from thea_agent.runtime.offers import Offers
from thea_agent.runtime.protocols import Protocol, Protocols, Step, describe, key_of
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo, prompts_repo, tool_repo

KEPT = "routine"
LOOK_BACK_DAYS = 14
ON_DAYS = 3
NEAR_MIN = 45
EARLY_MIN, LATE_MIN = 10, 30  # she asks from this long before the usual time until this long after
JUST_DONE = timedelta(hours=3)
BEFORE_BED = timedelta(minutes=50)
DAY_ENDS = timedelta(hours=4)  # after midnight it's still the same evening
THE_PROTOCOLS_OWN = timedelta(seconds=30)  # what's done this soon after one started is one of its steps
KEEP = 40
REPEATABLE = ("spotify_play", "home_control", "desktop_open")
WIND_DOWN = "wind down"


@dataclass(frozen=True)
class _Known:
    timezone: str
    started: dict[str, list[datetime]]  # protocols
    slept: list[datetime]
    calls: list[tuple[str, str, datetime]]  # tool, arguments as JSON, when


def usual(times: Sequence[datetime], now: datetime, timezone: str) -> datetime | None:
    """When he usually does it today, if that's about now and he hasn't yet."""
    local = now.astimezone(ZoneInfo(timezone))
    days: dict[int, float] = {}
    weekend = False
    for time in times:
        if abs(now - time) < JUST_DONE:
            return None
        at = time.astimezone(ZoneInfo(timezone))
        apart = (at.hour * 60 + at.minute) - (local.hour * 60 + local.minute)
        apart = (apart + 720) % 1440 - 720  # around midnight too
        ago = round((now - time) / timedelta(days=1))
        if abs(apart) <= NEAR_MIN and 1 <= ago <= LOOK_BACK_DAYS:
            days[ago] = apart
            weekend = weekend or _weekend(at) == _weekend(local)
    if len(days) < ON_DAYS or not weekend:
        return None
    middle = median(days.values())
    return now + timedelta(minutes=middle) if -LATE_MIN <= middle <= EARLY_MIN else None


def _weekend(local: datetime) -> bool:
    return (local - DAY_ENDS).weekday() >= 5


def _words(step: Step) -> str:
    match step.tool:
        case "spotify_play":
            return f"put on {step.arguments.get('query', 'music')}"
        case "desktop_open":
            return f"open {step.arguments.get('target', '')}"
        case _:
            text = describe(step)
            return text[:1].lower() + text[1:]


class Routines:
    def __init__(self, offers: Offers, protocols: Protocols, companion: Companion) -> None:
        self._offers = offers
        self._protocols = protocols
        self._companion = companion

    async def happened(self, name: str, now: datetime) -> None:
        """A protocol was started."""

        def keep() -> None:
            with transaction(self._companion.factory) as session:
                before = json.loads(prompts_repo.kept(session, KEPT).get(name) or "[]")
                kept = json.dumps([*before, now.isoformat()][-KEEP:])
                prompts_repo.put_kept(session, KEPT, name, kept, at=now)

        await asyncio.to_thread(keep)

    async def fire(self, now: datetime) -> None:
        """Called every minute."""
        if not self._companion.here or self._offers.open is not None or await self._companion.busy():
            return
        known = await asyncio.to_thread(self._read, now)
        if known is None:
            return
        for protocol, words in self._about_now(known, now, {p.name: p for p in await self._protocols.every()}):
            if await self._offers.propose(protocol, words, switches.ROUTINES):
                return

    def _about_now(self, known: _Known, now: datetime, protocols: dict[str, Protocol]) -> list[tuple[Protocol, str]]:
        found: list[tuple[Protocol, str]] = []
        for name, times in known.started.items():
            if name in protocols and usual(times, now, known.timezone) is not None:
                doing = "start winding down" if name == WIND_DOWN else f"start {name}"
                found.append((protocols[name], f"You usually {doing} about now. Want me to?"))
        if WIND_DOWN in protocols and all(p.name != WIND_DOWN for p, _ in found):
            recently = any(abs(now - t) < JUST_DONE for t in known.started.get(WIND_DOWN, []))
            if not recently and usual(known.slept, now + BEFORE_BED, known.timezone) is not None:
                words = "You usually turn in before long. Shall I start winding down?"
                found.append((protocols[WIND_DOWN], words))
        grouped: dict[tuple[str, str], list[datetime]] = defaultdict(list)
        for tool, arguments, at in known.calls:
            if not any(timedelta(0) <= at - t < THE_PROTOCOLS_OWN for ts in known.started.values() for t in ts):
                grouped[(tool, arguments)].append(at)
        for (tool, arguments), times in grouped.items():
            if usual(times, now, known.timezone) is not None:
                step = Step(tool=tool, arguments=json.loads(arguments))
                doing = _words(step)
                found.append(
                    (
                        Protocol(name=key_of(doing), start=[step], once=True),
                        f"You usually {doing} about now. Want me to?",
                    )
                )
        return found

    def _read(self, now: datetime) -> _Known | None:
        since = now - timedelta(days=LOOK_BACK_DAYS + 1)
        with transaction(self._companion.factory) as session:
            config = config_repo.get_config(session)
            if config is None or not switches.is_on(session, switches.ROUTINES):
                return None
            started = {
                name: [datetime.fromisoformat(t) for t in json.loads(kept or "[]")]
                for name, kept in prompts_repo.kept(session, KEPT).items()
            }
            calls = [
                (c.tool, json.dumps(c.arguments, sort_keys=True), c.created_at)
                for c in tool_repo.done_since(session, REPEATABLE, since)
                if c.created_at is not None and (c.tool != "desktop_open" or c.arguments.get("kind") == "app")
            ]
            slept = mode_repo.began_since(session, mode_repo.ASLEEP, since)
            return _Known(config.timezone or "UTC", started, slept, calls)
