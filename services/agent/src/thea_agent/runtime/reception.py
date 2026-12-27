"""What becomes of the things she says unasked, and what she learns from it (ADR 0028).

Each remark has a kind (he's back, it's late, something on the screen...) and a part of the day. Zach says something
within two minutes: answered. He doesn't: ignored. A kind or a time of day that's mostly ignored comes up less, never
down to nothing, so it can recover. Only counts are kept, never words. The counts behind knowing who's meant
(runtime/addressed.py) live here too.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from random import Random
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy.orm import Session, sessionmaker

from thea_db.db import transaction
from thea_db.repositories import config_repo, metric_repo

AREA, SOURCE = "learned", "thea"
ANSWER_IN = timedelta(minutes=2)
SETTLED_AFTER = timedelta(minutes=3)  # an answer may still be on its way through
REMEMBERED = timedelta(days=90)
EXPECTED = 0.35  # a remark needn't be answered to be welcome
CREDIT = 6  # as if this many had gone as expected before the first
LEAST = 0.15
# These need no answer, so silence says nothing about them. "Not now" does.
ROUTINE = frozenset({"morning", "evening", "back", "helpful", "urgent"})
UNWELCOME = 3  # "not now" says more than silence
SILENCE_S = 60 * 60
_LAST, _QUIET = "reception:last", "reception:quiet"
_PARTS = ((5, "night"), (12, "morning"), (17, "afternoon"), (24, "evening"))

_NOT_NOW = re.compile(
    r"^\W*(?:(?:please|thea|no|okay|ok)\W+)*(?:not (?:right )?now|not the time|leave me (?:alone|be)|be quiet|quiet"
    r"|hush|shut up|shush|stop(?: (?:it|talking|that))?|zip it|i'?m busy|don'?t (?:bother|interrupt) me)"
    r"(?:\W+(?:please|thea|thanks))*\W*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Seen:
    kind: str
    answered: int
    ignored: int
    willing: float


@dataclass(frozen=True)
class Learned:
    remarks: list[Seen]
    wrong: int  # answered, but it wasn't for her
    missed: int  # let pass, and he had to say it again with her name


def part_of_day(local: datetime) -> str:
    return next(name for until, name in _PARTS if local.hour < until)


def _willing(answered: float, ignored: float) -> float:
    share = (answered + EXPECTED * CREDIT) / (answered + ignored + CREDIT)
    return min(1.0, max(LEAST, round(share / EXPECTED, 3)))


class Reception:
    def __init__(self, factory: sessionmaker[Session], redis: Redis, *, rng: Random | None = None) -> None:
        self._factory = factory
        self._redis = redis
        self._rng = rng or Random()  # noqa: S311 -- only decides when she speaks

    async def said(self, kind: str, now: datetime) -> None:
        """She has just said something by herself."""
        await self._close(now)
        await self._redis.set(_LAST, json.dumps({"kind": kind, "at": now.isoformat()}), ex=24 * 3600)

    async def heard(self, text: str, now: datetime) -> None:
        """Zach has said or written something to her."""
        if (last := await self._last()) is None:
            return
        if now - last[1] > ANSWER_IN:
            await self._close(now)
        elif _NOT_NOW.match(text):
            await self.stopped(now)
        else:
            await self._redis.delete(_LAST)
            await self._reaction("yes", last, 1)

    async def stopped(self, now: datetime) -> None:
        """He cut her off. If that was a remark, it was the wrong moment."""
        last = await self._last()
        if last is None or now - last[1] > ANSWER_IN:
            return
        await self._redis.delete(_LAST)
        await self._redis.set(_QUIET, "1", ex=SILENCE_S)
        await self._reaction("no", last, UNWELCOME)

    async def settle(self, now: datetime) -> None:
        """Once a minute: a remark nobody answered was ignored."""
        last = await self._last()
        if last is not None and now - last[1] > SETTLED_AFTER:
            await self._close(now)

    async def quiet(self) -> bool:
        return bool(await self._redis.exists(_QUIET))

    async def willing(self, kind: str, now: datetime) -> float:
        """How likely she is to say something of this kind now: the lower of what he makes of the kind and the hour."""

        def read() -> tuple[dict[str, float], str]:
            with transaction(self._factory) as session:
                tz = self._zone(session)
                return self._counts(session, now, tz), part_of_day(now.astimezone(tz))

        counts, part = await asyncio.to_thread(read)
        tally: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
        for name, count in counts.items():
            what, _, rest = name.partition(":")
            if what != "remark":
                continue
            answer, this_kind, this_part = rest.split(":")
            for key in {f"kind {this_kind}", f"part {this_part}"}:
                tally[key][answer == "no"] += count
        if kind in ROUTINE:
            return _willing(*tally[f"kind {kind}"])
        return min(_willing(*tally[f"kind {kind}"]), _willing(*tally[f"part {part}"]))

    async def allows(self, kind: str, now: datetime) -> bool:
        return self._rng.random() < await self.willing(kind, now)

    async def count(self, what: str, now: datetime, by: int = 1) -> None:
        def save() -> None:
            with transaction(self._factory) as session:
                tz = self._zone(session)
                day = now.astimezone(tz).date()
                metric_repo.add(session, area=AREA, name=what, day=day, tz=tz, by=by, source=SOURCE)

        await asyncio.to_thread(save)

    async def learned(self, now: datetime) -> Learned:
        def read() -> dict[str, float]:
            with transaction(self._factory) as session:
                return self._counts(session, now, self._zone(session))

        counts = await asyncio.to_thread(read)
        kinds: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
        for name, count in counts.items():
            if name.startswith("remark:"):
                _, answer, kind, _ = name.split(":")
                kinds[kind][answer == "no"] += count
        remarks = [
            Seen(k, round(yes), round(no), _willing(yes, no))
            for k, (yes, no) in sorted(kinds.items())
            if k not in ROUTINE
        ]
        return Learned(remarks, round(counts.get("hearing:wrong", 0)), round(counts.get("hearing:missed", 0)))

    async def forget(self) -> None:
        def clear() -> None:
            with transaction(self._factory) as session:
                metric_repo.clear(session, AREA)

        await asyncio.to_thread(clear)
        await self._redis.delete(_LAST, _QUIET)

    async def _last(self) -> tuple[str, datetime] | None:
        kept = await self._redis.get(_LAST)
        if not kept:
            return None
        last = json.loads(kept)
        return str(last["kind"]), datetime.fromisoformat(last["at"])

    async def _close(self, now: datetime) -> None:
        last = await self._last()
        if last is not None and await self._redis.delete(_LAST):
            await self._reaction("no", last, 1)

    async def _reaction(self, answer: str, last: tuple[str, datetime], by: int) -> None:
        kind, at = last
        if kind in ROUTINE and by != UNWELCOME:
            return

        def zone() -> ZoneInfo:
            with transaction(self._factory) as session:
                return self._zone(session)

        part = part_of_day(at.astimezone(await asyncio.to_thread(zone)))
        await self.count(f"remark:{answer}:{kind}:{part}", at, by)

    @staticmethod
    def _zone(session: Session) -> ZoneInfo:
        config = config_repo.get_config(session)
        return ZoneInfo((config.timezone if config else None) or "UTC")

    @staticmethod
    def _counts(session: Session, now: datetime, tz: ZoneInfo) -> dict[str, float]:
        today = now.astimezone(tz).date()
        # A day further, so what was counted a moment after midnight is in it.
        return metric_repo.totals(session, AREA, today - REMEMBERED, today + timedelta(days=1), tz)
