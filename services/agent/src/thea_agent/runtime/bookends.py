"""The day's beginning and end out loud, and two things put together that belong together (ADR 0031).

Three occasions, each at most once a day, and only while Zach is at the PC: a word in the morning with the day on the
screen, a wrap-up in the evening with tomorrow on the screen, and a connection ("You slept badly and have a run
planned. Move it?"). What she knows is put together here and says what's unusual rather than the numbers, because
it's said out loud. A connection has to name the two things it joins, or it isn't one.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from redis.asyncio import Redis

from thea_agent.channels.base import ChannelKind
from thea_agent.integrations.google_calendar import Event
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime import switches
from thea_agent.runtime.companion import Companion, Remark, Situation
from thea_agent.runtime.context_builder import LiveContext, build_request, clean_awareness_text
from thea_agent.runtime.persona_guard import find_banned
from thea_agent.runtime.reception import ROUTINE
from thea_agent.stats.numbers import Series
from thea_agent.stats.today import AgendaItem, Today
from thea_agent.tools.views import BuiltInView, Row, SheetView
from thea_db.db import transaction
from thea_db.repositories.config_repo import ConfigSnapshot

logger = logging.getLogger(__name__)

MORNING_FROM, MORNING_TO = time(5), time(11)
EVENING, LATEST_EVENING = time(21), time(23, 59)
BEFORE_QUIET = timedelta(hours=1)  # out loud isn't possible any more once the quiet hours begin
CONNECT_FROM, CONNECT_TO = time(9), time(20)
SETTLED, AT_IT = timedelta(minutes=1), timedelta(minutes=10)
LOOKS_A_DAY = 6  # each costs a model call, also when it fails
MAX_CHARS, MAX_TOKENS = 360, 400
UNUSUAL = 0.15  # this far from the usual is worth a word
ENOUGH_DAYS = 5
MOST_ROWS = 6
_KEPT_S = 2 * 24 * 3600


class Joined(BaseModel):
    joins: list[str] = Field(description="The facts it puts together, two or more, from different areas. Else empty")
    text: str = Field(description="What you say, or empty")


@dataclass(frozen=True)
class Picture:
    areas: dict[str, list[str]] = field(default_factory=dict)  # sleep, calendar, weather... -> what's known
    tomorrow: list[Row] = field(default_factory=list)


@cache
def _prompt(name: str) -> str:
    return (Path(__file__).parent / "prompts" / f"{name}.md").read_text(encoding="utf-8").strip()


def _clock(moment: datetime, tz: ZoneInfo, *, imperial: bool) -> str:
    local = moment.astimezone(tz)
    return f"{local:%I:%M %p}".lstrip("0") if imperial else f"{local:%H:%M}"


def _against_usual(series: Series, today: date, less: str, more: str) -> str | None:
    known = [v for d, v in series.points if v is not None and d < today]
    now = dict(series.points).get(today)
    if now is None or len(known) < ENOUGH_DAYS:
        return None
    usual = sum(known) / len(known)
    if usual and abs(now - usual) >= UNUSUAL * usual:
        return less if now < usual else more
    return None


def _body(series: Sequence[Series], today: date) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for s in series:
        line = None
        if s.measure.name == "hours":
            line = _against_usual(
                s, today, "Last night they slept clearly less than usual.", "Last night they slept longer than usual."
            )
            area = "sleep"
        elif s.measure.name == "resting_heart_rate":
            line = _against_usual(s, today, "", "Their resting heart rate is clearly higher than usual.")
            area = "body"
        elif s.measure.name == "running_miles":
            runs = [d for d, miles in s.points if miles]
            gap = (today - runs[-1]).days if runs else 0
            line = f"Their last run was {gap} days ago." if gap > 1 else None
            area = "running"
        if line:
            found.setdefault(area, []).append(line)
    return found


def picture(
    day: Today, events: Sequence[Event], series: Sequence[Series], weather: str, now: datetime, *, imperial: bool
) -> Picture:
    tz = ZoneInfo(day.timezone)
    next_day = day.date + timedelta(days=1)

    def at(start: datetime | date) -> str:
        return _clock(start, tz, imperial=imperial) if isinstance(start, datetime) else "all day"

    def planned(item: AgendaItem) -> str:
        over = isinstance(item.end, datetime) and item.end <= now
        return f"Today{' (over)' if over else ''} at {at(item.start)}: {item.title}"

    areas = _body(series, day.date)
    coming = [e for e in events if not e.declined]
    calendar = [planned(i) for i in day.agenda.items] + [f"Tomorrow at {at(e.start)}: {e.title}" for e in coming]
    if day.agenda.state == "ok" and not day.agenda.items:
        calendar.append("Nothing on the calendar today.")
    if calendar:
        areas["calendar"] = calendar
    if day.reminders:
        areas["reminders"] = [f"Due today or overdue: {r.text}" for r in day.reminders]
    if day.tasks:
        areas["tasks"] = [f"{'Overdue' if t.late else 'For today'}: {t.title}" for t in day.tasks[:MOST_ROWS]]
    if day.habits:
        done = [h.name for h in day.habits if h.stats.today]
        left = [h.name for h in day.habits if h.stats.due and not h.stats.today]
        areas["habits"] = [
            *([f"Done today: {', '.join(done)}."] if done else []),
            *([f"Still to do today: {', '.join(left)}."] if left else []),
        ]
    if weather:
        areas["weather"] = [weather]
    if day.news:
        areas["accounts"] = list(day.news[:3])
    tomorrow = [Row(label=e.title[:60] or "Busy", value=at(e.start)) for e in coming if _day(e.start, tz) == next_day]
    return Picture({k: v for k, v in areas.items() if v}, tomorrow[:MOST_ROWS])


def _day(start: datetime | date, tz: ZoneInfo) -> date:
    return start.astimezone(tz).date() if isinstance(start, datetime) else start


class Bookends:
    def __init__(
        self,
        companion: Companion,
        redis: Redis,
        llm: StructuredLLM,
        *,
        look: Callable[[datetime], Awaitable[Picture]],
        show: Callable[[BuiltInView | SheetView], object],
    ) -> None:
        self._companion = companion
        self._redis = redis
        self._llm = llm
        self._look = look
        self._show = show

    async def fire(self, now: datetime) -> None:
        """Called every minute."""
        companion = self._companion
        since = companion.at_it_since
        if not companion.here or since is None or now - since < SETTLED or await companion.busy():
            return
        situation = await companion.situation(now)
        if situation is None or not await companion.may_speak(now):
            return
        local = now.astimezone(ZoneInfo(situation.config.timezone or "UTC"))
        occasion = await self._occasion(situation.config, local, now - since)
        if occasion is None or (occasion in ROUTINE and not await asyncio.to_thread(self._wanted)):
            return
        if occasion == "connect" and not await companion.reception.allows("connect", now):
            await self._used(occasion, local)
            return
        seen = await self._look(now)
        if occasion == "connect" and len(seen.areas) < 2:
            await self._redis.set(self._key(occasion, local), "1", ex=3600)  # an account may still come up
            return
        if not await companion.one_more("bookend", LOOKS_A_DAY, situation.config, now):
            return
        try:
            text = await self._words(occasion, seen, situation, now)
        except LLMUnavailable as err:
            logger.warning("nothing said (%s): %s", occasion, err)
            return
        await self._used(occasion, local)
        # Things move on while she thinks.
        if not text or not companion.here or await companion.busy():
            return
        if occasion == "morning":
            self._show(BuiltInView(name="day"))
        elif occasion == "evening" and seen.tomorrow:
            self._show(SheetView(title="Tomorrow", look="facts", rows=seen.tomorrow))
        # Event titles and the like are other people's words, so what follows from this counts as having read them.
        await companion.bring_up(text, occasion, situation.config, now, outside=True)

    def _wanted(self) -> bool:
        with transaction(self._companion.factory) as session:
            return switches.is_on(session, switches.BOOKENDS)

    @staticmethod
    def _key(occasion: str, local: datetime) -> str:
        return f"bookend:{occasion}:{local.date()}"

    async def _used(self, occasion: str, local: datetime) -> None:
        await self._redis.set(self._key(occasion, local), "1", ex=_KEPT_S)

    async def _occasion(self, config: ConfigSnapshot, local: datetime, at_it: timedelta) -> str | None:
        clock = local.time()
        wrap_up = datetime.combine(local.date(), EVENING, local.tzinfo)
        quiet = config.do_not_disturb_start
        if quiet is not None and quiet > CONNECT_TO:
            wrap_up = min(wrap_up, datetime.combine(local.date(), quiet, local.tzinfo) - BEFORE_QUIET)
        if MORNING_FROM <= clock < MORNING_TO:
            greeted = await self._redis.exists(f"arrival:day:{local.date()}", self._key("morning", local))
            if not greeted:
                return "morning"
        if local >= wrap_up and clock <= LATEST_EVENING and not await self._redis.exists(self._key("evening", local)):
            return "evening"
        if CONNECT_FROM <= clock < CONNECT_TO and at_it >= AT_IT:
            if not await self._redis.exists(self._key("connect", local)):
                return "connect"
        return None

    async def _words(self, occasion: str, seen: Picture, situation: Situation, now: datetime) -> str:
        model = situation.config.default_model or situation.config.fast_model
        if model is None:
            return ""
        facts = [f"- {area}: {clean_awareness_text(line)}" for area, lines in seen.areas.items() for line in lines]
        talk = [
            f"- {'You' if t.role == 'assistant' else 'Them'}: {clean_awareness_text(t.content)}"
            for t in situation.turns
        ]
        parts = [_prompt("bookend"), "", _prompt(occasion), "", "<facts>", *facts, "</facts>"]
        if talk:
            parts += ["<conversation>", *talk, "</conversation>"]
        live = LiveContext(
            now=now,
            timezone=situation.config.timezone,
            location=situation.config.location,
            known=situation.known,
            humor=situation.humor,
        )
        request = build_request(situation.layers, ChannelKind.DESKTOP, live, history=[], user_message="\n".join(parts))
        if occasion == "connect":
            joined = await self._llm.structured(request, model=model, max_tokens=MAX_TOKENS, output_format=Joined)
            text = joined.text if len(joined.joins) >= 2 else ""
        else:
            remark = await self._llm.structured(request, model=model, max_tokens=MAX_TOKENS, output_format=Remark)
            text = remark.text if remark.worth_saying else ""
        text = " ".join(text.split())
        return "" if len(text) > MAX_CHARS or find_banned(text) else text
