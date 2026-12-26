"""When she speaks up without a reason on the screen (docs/agent-runtime.md#moments).

What sets it off is decided here, from the clock and whether anyone's at the PC, so it costs nothing until there's a
reason: he's back after a while, something he had planned is behind him, it's far past midnight, it's been hours
without a break, or it's simply time for something to occur to her, at a moment nobody could predict. The model then
gets one look and may let it pass.
What it says goes the way of every remark (companion.py), with the same switch, the same gap and the same quiet.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from functools import cache
from pathlib import Path
from random import Random
from zoneinfo import ZoneInfo

from redis.asyncio import Redis

from thea_agent.channels.base import ChannelKind
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime.companion import MAX_REMARK_CHARS, MAX_TOKENS, Companion, Remark, Situation
from thea_agent.runtime.context_builder import ClaudeRequest, LiveContext, build_request, clean_awareness_text
from thea_agent.runtime.persona_guard import find_banned
from thea_db.db import transaction
from thea_db.repositories import memory_repo

logger = logging.getLogger(__name__)

AWAY = timedelta(hours=1)
SETTLED, NEWS = timedelta(minutes=1), timedelta(minutes=10)  # he sits down first, and after a while it's no news
LONG_STRETCH = timedelta(hours=2, minutes=30)
LATE_FROM, LATE_TO = time(0, 30), time(5)
LATE_AFTER = timedelta(minutes=30)  # checking something quickly isn't being up late
THOUGHT_LEAST, THOUGHT_MOST = timedelta(minutes=75), timedelta(minutes=200)
STALE = timedelta(hours=1)  # a thought that came due while nobody was there is let go
ASKED_A_DAY = 8  # each look costs a model call
ASKING_FROM, ASKING_TO = time(9), time(21)  # how something went is a daytime question
ASKED_WITHIN = 3  # days
HEARD_SINCE = 8
SAID_KEPT = 8
_DAY_S = 24 * 3600
_NEXT, _SAID = "moment:next", "moment:said"


@dataclass(frozen=True)
class _Occasion:
    kind: str
    why: str
    plan: list[str] = field(default_factory=list)  # what was planned, and what she has heard since
    since: list[str] = field(default_factory=list)
    plan_id: int | None = None


@cache
def _instructions() -> str:
    return (Path(__file__).parent / "prompts" / "moment.md").read_text(encoding="utf-8").strip()


def _roughly(length: timedelta) -> str:
    hours = round(length / timedelta(hours=1) * 2) / 2
    return "an hour" if hours <= 1 else f"{hours:g} hours"


class Moments:
    def __init__(
        self,
        companion: Companion,
        redis: Redis,
        llm: StructuredLLM,
        *,
        facts: Callable[[], Awaitable[list[str]]],
        rng: Random | None = None,
    ) -> None:
        self._companion = companion
        self._redis = redis
        self._llm = llm
        self._facts = facts
        self._rng = rng or Random()  # noqa: S311 -- only decides when she speaks
        self.thoughts = True
        self._back_from: datetime | None = None
        self._long_said: datetime | None = None

    def forget(self) -> None:
        self._back_from = self._long_said = None

    async def fire(self, now: datetime) -> None:
        companion = self._companion
        await companion.reception.settle(now)
        if not companion.here or await companion.busy():
            return
        situation = await companion.situation(now)
        if situation is None or not await companion.may_speak(now):
            return
        occasion = await self._occasion(now, ZoneInfo(situation.config.timezone or "UTC"))
        if occasion is None or not await companion.reception.allows(occasion.kind, now):
            return
        if not await companion.one_more("moment", ASKED_A_DAY, situation.config, now):
            return
        if occasion.plan_id is not None:
            await asyncio.to_thread(self._asked, occasion.plan_id)
        text = await self._think(occasion, situation, now)
        # Things move on while she thinks.
        if not text or not companion.here or await companion.busy():
            return
        if await companion.bring_up(text, occasion.kind, situation.config, now):
            await self._redis.lpush(_SAID, text)
            await self._redis.ltrim(_SAID, 0, SAID_KEPT - 1)
            await self._redis.expire(_SAID, 7 * _DAY_S)

    async def _occasion(self, now: datetime, zone: ZoneInfo) -> _Occasion | None:
        """Why now, if there's a reason. Each is used up by looking at it, also when she then has nothing to say."""
        since, back = self._companion.at_it_since, self._companion.back
        if since is None:
            return None
        if back is not None and back.at != self._back_from and back.gone >= AWAY:
            if SETTLED <= now - back.at <= NEWS:
                self._back_from = back.at
                why = f"They just came back to the computer. It hadn't been used for about {_roughly(back.gone)}."
                return _Occasion("back", why)
        local = now.astimezone(zone)
        if LATE_FROM <= local.time() < LATE_TO and now - since >= LATE_AFTER:
            if await self._redis.set(f"moment:late:{local.date()}", "1", nx=True, ex=2 * _DAY_S):
                return _Occasion("late", f"It's late, {local:%H:%M}, and they're still at it.")
        if (plan := await self._over(now, local)) is not None:
            return plan
        if now - max(since, self._long_said or since) >= LONG_STRETCH:
            self._long_said = now
            why = f"They've been at the computer for about {_roughly(now - since)} without a real break."
            return _Occasion("long", why)
        if self.thoughts and await self._something_occurs(now):
            return _Occasion("thought", "No particular reason: a quiet moment, and something may have occurred to you.")
        return None

    async def _over(self, now: datetime, local: datetime) -> _Occasion | None:
        """Something he had planned that's behind him now. One a day at most."""
        if now - (self._companion.at_it_since or now) < SETTLED or not ASKING_FROM <= local.time() < ASKING_TO:
            return None
        key = f"moment:followup:{local.date()}"
        if await self._redis.exists(key):
            return None
        plan = await asyncio.to_thread(self._planned, local)
        # Looked for again in an hour if there was none: a conversation may still be on its way into memory.
        await self._redis.set(key, "1", ex=2 * _DAY_S if plan is not None else 3600)
        return plan

    def _planned(self, local: datetime) -> _Occasion | None:
        # A memory's day is kept as noon UTC, so its date is read in UTC and compared with his.
        today = datetime.combine(local.date(), time(0), tzinfo=UTC)
        with transaction(self._companion.factory) as session:
            waiting = memory_repo.to_ask_after(session, today - timedelta(days=ASKED_WITHIN), today)
            if not waiting:
                day = memory_repo.from_source(session, memory_repo.CALENDAR_SOURCE, today - timedelta(days=1), today)
                why = "This was yesterday. If one of these is worth asking about, ask how it went."
                return _Occasion("followup", why, [m.content for m in day]) if day else None
            plan = waiting[0]
            at = plan.occurred_at or today
            heard = memory_repo.created_since(session, at.replace(hour=0, minute=0), limit=HEARD_SINCE + 1)
        days = (today.date() - at.astimezone(UTC).date()).days
        when = "yesterday" if days == 1 else f"{days} days ago"
        since = [m.content for m in heard if m.id != plan.id][:HEARD_SINCE]
        why = f"What they had planned for {when} is over, and you'd like to know how it went."
        return _Occasion("followup", why, [plan.content], since, plan.id)

    def _asked(self, plan_id: int) -> None:
        with transaction(self._companion.factory) as session:
            memory_repo.set_ask_after(session, plan_id, on=False)

    async def _something_occurs(self, now: datetime) -> bool:
        kept = await self._redis.get(_NEXT)
        due = datetime.fromisoformat(str(kept)) if kept else None
        if due is not None and now < due:
            return False
        after = THOUGHT_LEAST + (THOUGHT_MOST - THOUGHT_LEAST) * self._rng.random()
        await self._redis.set(_NEXT, (now + after).isoformat(), ex=7 * _DAY_S)
        return due is not None and now - due < STALE

    async def _think(self, occasion: _Occasion, situation: Situation, now: datetime) -> str:
        model = situation.config.default_model or situation.config.fast_model
        if model is None:
            return ""
        request = await self._request(occasion, situation, now)
        try:
            remark = await self._llm.structured(request, model=model, max_tokens=MAX_TOKENS, output_format=Remark)
        except LLMUnavailable as err:
            logger.warning("nothing said (%s): %s", occasion.kind, err)
            return ""
        text = " ".join(remark.text.split())
        if not remark.worth_saying or len(text) > MAX_REMARK_CHARS or find_banned(text):
            return ""
        return text

    async def _request(self, occasion: _Occasion, situation: Situation, now: datetime) -> ClaudeRequest:
        def fenced(tag: str, lines: list[str]) -> list[str]:
            return [f"<{tag}>", *(f"- {clean_awareness_text(line)}" for line in lines), f"</{tag}>"] if lines else []

        said = [str(text) for text in await self._redis.lrange(_SAID, 0, -1)]
        talk = [f"{'You' if t.role == 'assistant' else 'Them'}: {t.content}" for t in situation.turns]
        parts = [
            _instructions(),
            "",
            f"Why now: {occasion.why}",
            "",
            *fenced("plan", occasion.plan),
            *fenced("since", occasion.since),
            *fenced("facts", await self._facts()),
            *fenced("conversation", talk),
            *fenced("said", said),
        ]
        live = LiveContext(
            now=now,
            timezone=situation.config.timezone,
            location=situation.config.location,
            known=situation.known,
            humor=situation.humor,
        )
        return build_request(situation.layers, ChannelKind.DESKTOP, live, history=[], user_message="\n".join(parts))
