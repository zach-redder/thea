"""Coming up with the PC: when Zach signs in, she reports in out loud (docs/agent-runtime.md#nudges).

infra/local/thea.ps1 passes on when he signed in. A restart or a crash later that day carries the same
moment, so it's greeted once, and only while it's news.

Saying goodnight leaves her asleep, so signing in the next morning also wakes her. A nap, private and off stay
as they are.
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
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime.bookends import MORNING_FROM, MORNING_TO
from thea_agent.runtime.companion import wants_remarks
from thea_agent.runtime.context_builder import LiveContext, PromptLayers, build_request, clean_awareness_text
from thea_agent.runtime.delivery import untoned
from thea_agent.runtime.prompt_loader import load_layers
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo
from thea_db.repositories.config_repo import ConfigSnapshot

logger = logging.getLogger(__name__)

FRESH = timedelta(minutes=10)
A_NIGHT = timedelta(hours=4)  # asleep this long, signing in means good morning
WAIT_S = 150.0  # the speech models take a while to load
LOOK_EVERY_S = 2.0
MAX_CHARS = 320  # the voice has a monthly allowance
MAX_TOKENS = 200
BY = "sign-in"
_KEPT_S = 2 * 24 * 3600


class Greeting(BaseModel):
    text: str = Field(description="What you say")


@cache
def _instructions() -> str:
    return (Path(__file__).parent / "prompts" / "arrival.md").read_text(encoding="utf-8").strip()


def _shortened(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= MAX_CHARS:
        return text
    cut = text[:MAX_CHARS]
    end = max(cut.rfind(mark) for mark in ".!?")
    return cut[: end + 1] if end > 0 else cut.rsplit(" ", 1)[0]


class Arrival:
    def __init__(
        self,
        factory: sessionmaker[Session],
        redis: Redis,
        llm: StructuredLLM,
        *,
        facts: Callable[[], Awaitable[list[str]]],
        can_speak: Callable[[], Awaitable[bool]],
        busy: Callable[[], Awaitable[bool]],
        keep: Callable[[str, ConfigSnapshot, datetime], Awaitable[bool]],
        say: Callable[[str], Awaitable[bool]],
        note: Callable[[str, str], Awaitable[bool]],
        show_day: Callable[[], object],
        switched: Callable[[str, str], Awaitable[None]],
        clock: Callable[[], datetime],
    ) -> None:
        self._factory = factory
        self._redis = redis
        self._llm = llm
        self._facts = facts
        self._can_speak = can_speak
        self._busy = busy
        self._keep = keep
        self._say = say
        self._note = note
        self._show_day = show_day
        self._switched = switched
        self._clock = clock
        self.wait_s, self.look_every_s = WAIT_S, LOOK_EVERY_S

    async def greet(self, signed_in: datetime) -> bool:
        """True if she said something."""
        if not timedelta(0) <= self._clock() - signed_in < FRESH:
            return False
        if await asyncio.to_thread(self._good_morning, signed_in):
            await self._switched(mode_repo.ACTIVE, BY)
        config, layers = await asyncio.to_thread(self._read)
        if config is None or not wants_remarks(config):
            return False
        if not await self._redis.set(f"arrival:{signed_in.isoformat()}", "1", nx=True, ex=_KEPT_S):
            return False
        aloud = await self._voice_is_up()
        now = self._clock()
        took = round((now - signed_in).total_seconds())
        local = now.astimezone(ZoneInfo(config.timezone or "UTC"))
        again = not await self._redis.set(f"arrival:day:{local.date()}", "1", nx=True, ex=_KEPT_S)
        text = await self._words(config, layers, took if aloud else None, again, now)
        if await self._busy():  # Zach got there first
            return False
        config, _ = await asyncio.to_thread(self._read)
        if config is None or not wants_remarks(config) or not await self._keep(text, config, now):
            return False
        if not again and MORNING_FROM <= local.time() < MORNING_TO:  # this is the morning word (bookends.py)
            self._show_day()
        if not (aloud and await self._say(text)):
            await self._note("THEA", text)
        return True

    def _good_morning(self, signed_in: datetime) -> bool:
        with transaction(self._factory) as session:
            config, since = config_repo.get_config(session), mode_repo.since(session)
            if config is None or config.mode != mode_repo.ASLEEP or since is None or signed_in - since < A_NIGHT:
                return False
            if not config.comments_unasked or config.do_not_disturb:
                return False
            return mode_repo.switch(session, mode_repo.ACTIVE, at=self._clock(), by=BY)

    def _read(self) -> tuple[ConfigSnapshot | None, PromptLayers]:
        with transaction(self._factory) as session:
            return config_repo.get_config(session), load_layers(session)

    async def _voice_is_up(self) -> bool:
        try:
            async with asyncio.timeout(self.wait_s):
                while not await self._can_speak():  # noqa: ASYNC110 -- it's another process coming up
                    await asyncio.sleep(self.look_every_s)
        except TimeoutError:
            return False
        return True

    async def _words(
        self, config: ConfigSnapshot, layers: PromptLayers, took: int | None, again: bool, now: datetime
    ) -> str:
        started = f"Everything was up {took} seconds after they signed in." if took else "The room's voice isn't up."
        plain = f"I'm up. That took {took} seconds." if took else "I'm up, but my voice isn't."
        model = config.default_model or config.fast_model
        if model is None:
            return plain
        facts = "\n".join(f"- {clean_awareness_text(f)}" for f in [started, *await self._facts()])
        parts = [_instructions(), f"<facts>\n{facts}\n</facts>"]
        if again:
            parts.append("You already said hello today: one short sentence, under fifteen words, nothing repeated.")
        live = LiveContext(now=now, timezone=config.timezone, location=config.location)
        request = build_request(layers, ChannelKind.VOICE, live, history=[], user_message="\n\n".join(parts))
        try:
            found = await self._llm.structured(request, model=model, max_tokens=MAX_TOKENS, output_format=Greeting)
        except LLMUnavailable as err:
            logger.warning("no greeting from the model: %s", err)
            return plain
        return _shortened(untoned(found.text)) or plain
