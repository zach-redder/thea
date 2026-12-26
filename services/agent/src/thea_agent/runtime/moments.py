"""When she speaks up without a reason on the screen (docs/agent-runtime.md#moments).

What sets it off is decided here, from the clock and whether anyone's at the PC, so it costs nothing until there's a
reason: he's back after a while, it's far past midnight, it's been hours without a break, or it's simply time for
something to occur to her, at a moment nobody could predict. The model then gets one look and may let it pass.
What it says goes the way of every remark (companion.py), with the same switch, the same gap and the same quiet.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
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

logger = logging.getLogger(__name__)

AWAY = timedelta(hours=1)
SETTLED, NEWS = timedelta(minutes=1), timedelta(minutes=10)  # he sits down first, and after a while it's no news
LONG_STRETCH = timedelta(hours=2, minutes=30)
LATE_FROM, LATE_TO = time(0, 30), time(5)
LATE_AFTER = timedelta(minutes=30)  # checking something quickly isn't being up late
THOUGHT_LEAST, THOUGHT_MOST = timedelta(minutes=75), timedelta(minutes=200)
STALE = timedelta(hours=1)  # a thought that came due while nobody was there is let go
ASKED_A_DAY = 8  # each look costs a model call
SAID_KEPT = 8
_DAY_S = 24 * 3600
_NEXT, _SAID = "moment:next", "moment:said"


@dataclass(frozen=True)
class _Occasion:
    kind: str
    why: str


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
        if not companion.here or await companion.busy():
            return
        situation = await companion.situation(now)
        if situation is None or not await companion.may_speak(now):
            return
        occasion = await self._occasion(now, ZoneInfo(situation.config.timezone or "UTC"))
        if occasion is None or not await companion.one_more("moment", ASKED_A_DAY, situation.config, now):
            return
        text = await self._think(occasion, situation, now)
        # Things move on while she thinks.
        if not text or not companion.here or await companion.busy():
            return
        if await companion.bring_up(text, situation.config, now):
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
        if now - max(since, self._long_said or since) >= LONG_STRETCH:
            self._long_said = now
            why = f"They've been at the computer for about {_roughly(now - since)} without a real break."
            return _Occasion("long", why)
        if self.thoughts and await self._something_occurs(now):
            return _Occasion("thought", "No particular reason: a quiet moment, and something may have occurred to you.")
        return None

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
            *fenced("facts", await self._facts()),
            *fenced("conversation", talk),
            *fenced("said", said),
        ]
        live = LiveContext(
            now=now,
            timezone=situation.config.timezone,
            location=situation.config.location,
            known=situation.known,
        )
        return build_request(situation.layers, ChannelKind.DESKTOP, live, history=[], user_message="\n".join(parts))
