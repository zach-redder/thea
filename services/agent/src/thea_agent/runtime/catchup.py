"""He was away and is back: the lights come up and she says what he missed (ADR 0034).

Being away is measured by the gap since he was last here, not by anyone leaving: a PC that goes to sleep tells nobody.
"Here" is the PC in use, words he said to her, or the phone saying he just came home. An hour or more is an absence,
and each one is told once: by her, seconds after he's back, or inside her answer when he speaks first.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from redis.asyncio import Redis

from thea_agent.channels.base import ChannelKind
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime import switches
from thea_agent.runtime.bookends import MORNING_FROM, MORNING_TO
from thea_agent.runtime.companion import Companion, Situation, quiet_hours
from thea_agent.runtime.context_builder import Away, LiveContext, build_request, clean_awareness_text, roughly
from thea_agent.runtime.delivery import untoned
from thea_agent.runtime.persona_guard import find_banned
from thea_db.db import transaction
from thea_db.repositories import config_repo, conversation_repo, mode_repo

logger = logging.getLogger(__name__)

AWAY = timedelta(hours=1)
A_NIGHT = timedelta(hours=4)  # asleep this long, being back in the morning wakes her
NEWS_FOR = timedelta(minutes=15)  # after that he has long since looked himself
STILL_HERE = timedelta(minutes=3)  # after his last words, and after coming home
JUST_WOKE = timedelta(minutes=3)  # without a tick: the PC slept, and what was in front then says nothing yet
SETTLE_S = 6.0
FULL, SOFT = 80, 30  # percent
MAX_CHARS, MAX_TOKENS = 360, 250
MAX_LINES = 16
BY = "back"
_LAST, _AWAY = "here:last", "here:away"
_KEPT_S = 30 * 24 * 3600


class Report(BaseModel):
    text: str = Field(description="What you say")


@cache
def _instructions() -> str:
    return (Path(__file__).parent / "prompts" / "catchup.md").read_text(encoding="utf-8").strip()


class Catchup:
    def __init__(
        self,
        companion: Companion,
        redis: Redis,
        llm: StructuredLLM,
        *,
        missed: Callable[[datetime, datetime], Awaitable[list[str]]],
        lights: Callable[[int], Awaitable[None]],
        came_home: Callable[[], Awaitable[datetime | None]],
        show_day: Callable[[], object],
        switched: Callable[[str, str], Awaitable[None]],
        clock: Callable[[], datetime],
    ) -> None:
        """`missed`: what happened between two moments. `lights`: brings them up to so many percent, if they're off.
        `came_home`: since when the phone says he's home."""
        self._companion = companion
        self._redis = redis
        self._llm = llm
        self._missed = missed
        self._lights = lights
        self._came_home = came_home
        self._show_day = show_day
        self._switched = switched
        self._clock = clock
        self.settle_s = SETTLE_S
        self.paused = False  # she's reporting in after a start (arrival.py), and tells it there
        self._heard: datetime | None = None
        self._ticked: datetime | None = None
        self._back: datetime | None = None
        self._lit = False
        self._one = asyncio.Lock()
        self._settling: asyncio.Task[None] | None = None
        self._lighting: asyncio.Task[None] | None = None

    def arrived(self) -> None:
        """Something says he has just come back. Not at once: he sits down first."""
        if self._settling is None or self._settling.done():
            self._settling = asyncio.create_task(self._settle())

    async def _settle(self) -> None:
        await asyncio.sleep(self.settle_s)
        try:
            await self._tell(self._clock())
        except Exception as err:  # nobody waits for this, and the next minute tries again
            logger.warning("couldn't say what was missed (%s)", type(err).__name__)

    async def close(self) -> None:
        for task in (self._settling, self._lighting):
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def fire(self, now: datetime) -> None:
        """Called every minute."""
        woke = self._ticked is not None and now - self._ticked >= JUST_WOKE
        self._ticked = now
        if woke:
            await self._since(now, here=False)
            return
        await self._tell(now)

    async def heard(self, now: datetime) -> None:
        """He's talking to her, so he's here."""
        self._heard = now
        await self._since(now, here=True)

    async def due(self, now: datetime) -> bool:
        """He was away and hasn't heard what he missed."""
        return await self._since(now, here=False) is not None and await asyncio.to_thread(self._wanted)

    async def news(self, now: datetime) -> Away | None:
        """What to work into an answer: how long he was away and what he missed. None: he wasn't, or knows."""
        since = await self._since(now, here=await self._here(now))
        if since is None or self._companion.company or not await asyncio.to_thread(self._wanted):
            return None
        situation = await self._companion.situation(now)
        if situation is not None:
            self._lighting = asyncio.create_task(self._light_up(situation, now))  # the answer doesn't wait for it
        return Away(since, tuple((await self._missed(since, now))[:MAX_LINES]))

    def is_here(self) -> bool:
        return self._companion.here or self._companion.in_view

    async def told(self) -> None:
        self._back, self._lit = None, False
        self._companion.returning = False
        await self._redis.delete(_AWAY)

    async def _here(self, now: datetime) -> bool:
        if self.is_here() or (self._heard is not None and now - self._heard < STILL_HERE):
            return True
        home = await self._came_home()
        return home is not None and now - home < STILL_HERE

    async def _since(self, now: datetime, *, here: bool) -> datetime | None:
        """Since when he was away, if that hasn't been told yet."""
        away, last = await self._redis.mget(_AWAY, _LAST)
        if away is None:
            seen = datetime.fromisoformat(str(last)) if last else await asyncio.to_thread(self._last_words)
            if seen is not None and now - seen >= AWAY:
                away = seen.isoformat()
                await self._redis.set(_AWAY, away, ex=_KEPT_S)
        if here:
            await self._redis.set(_LAST, now.isoformat(), ex=_KEPT_S)
            if away is not None and self._back is None:
                self._back = now
                self._companion.returning = True
                self._companion.at_it_since = now if self._companion.here else None
        return datetime.fromisoformat(str(away)) if away is not None else None

    def _last_words(self) -> datetime | None:
        with transaction(self._companion.factory) as session:
            return conversation_repo.last_words_at(session)

    def _wanted(self) -> bool:
        with transaction(self._companion.factory) as session:
            return switches.is_on(session, switches.CATCH_UP)

    def _good_morning(self, now: datetime) -> bool:
        """Saying goodnight left her asleep. Being back in the morning wakes her, like signing in does."""
        with transaction(self._companion.factory) as session:
            config, since = config_repo.get_config(session), mode_repo.since(session)
            if config is None or config.mode != mode_repo.ASLEEP or since is None or now - since < A_NIGHT:
                return False
            local = now.astimezone(ZoneInfo(config.timezone or "UTC")).time()
            if local < MORNING_FROM or not config.comments_unasked or config.do_not_disturb:
                return False
            return mode_repo.switch(session, mode_repo.ACTIVE, at=now, by=BY)

    async def _tell(self, now: datetime) -> None:
        if self.paused or self._one.locked():
            return
        async with self._one:
            here = await self._here(now)
            since = await self._since(now, here=here)
            if since is None or not here:
                return
            if self._back is not None and now - self._back > NEWS_FOR:
                await self.told()
                return
            if not await asyncio.to_thread(self._wanted):
                await self.told()
                return
            if await asyncio.to_thread(self._good_morning, now):
                await self._switched(mode_repo.ACTIVE, BY)
            companion = self._companion
            situation = await companion.situation(now)
            if situation is None:
                return
            await self._light_up(situation, now)
            if await companion.busy():
                return
            if not await companion.reception.allows("back", now):
                await self.told()
                return
            text = await self._words(since, situation, now)
            # He may have spoken first, and then it was in the answer.
            if not text or await companion.busy() or await self._redis.get(_AWAY) is None:
                return
            await self.told()
            await self._morning(situation, now)
            await companion.bring_up(text, "back", situation.config, now, outside=True, aloud=True)

    async def _light_up(self, situation: Situation, now: datetime) -> None:
        if self._lit:
            return
        self._lit = True
        try:
            await self._lights(SOFT if quiet_hours(situation.config, now) else FULL)
        except Exception as err:  # they can wait; what happened can't
            logger.warning("couldn't bring up the lights (%s)", type(err).__name__)

    async def _morning(self, situation: Situation, now: datetime) -> None:
        """In the morning this is the morning word too (bookends.py), so the day goes with it."""
        local = now.astimezone(ZoneInfo(situation.config.timezone or "UTC"))
        if MORNING_FROM <= local.time() < MORNING_TO:
            if await self._redis.set(f"arrival:day:{local.date()}", "1", nx=True, ex=2 * 24 * 3600):
                self._show_day()

    async def _words(self, since: datetime, situation: Situation, now: datetime) -> str:
        """Empty: not yet, the network may still be coming up."""
        model = situation.config.default_model or situation.config.fast_model
        if model is None:
            return ""
        lines = [clean_awareness_text(line) for line in (await self._missed(since, now))[:MAX_LINES]]
        parts = [
            _instructions(),
            f"They were away for about {roughly(now - since)}.",
            "<missed>",
            *(f"- {line}" for line in lines),
            "</missed>",
        ]
        live = LiveContext(
            now=now,
            timezone=situation.config.timezone,
            location=situation.config.location,
            known=situation.known,
            humor=situation.humor,
        )
        request = build_request(situation.layers, ChannelKind.DESKTOP, live, history=[], user_message="\n".join(parts))
        try:
            report = await self._llm.structured(request, model=model, max_tokens=MAX_TOKENS, output_format=Report)
        except LLMUnavailable as err:
            logger.warning("couldn't say what was missed: %s", err)
            return ""
        text = " ".join(untoned(report.text).split())
        return "" if len(text) > MAX_CHARS or find_banned(text) else text
