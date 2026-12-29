"""Puts what Zach has to do on her list by herself, wherever it's written down (docs/focus.md).

What's found is other people's words. It becomes the title of a task and nothing else: no model that has tools reads
the texts, and a list with such titles in it counts as outside text from then on.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.focus.tasks import TaskBook
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime import switches
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_db.db import transaction
from thea_db.repositories import config_repo

logger = logging.getLogger(__name__)

AT_ONCE = 25  # from one place; the rest comes in with the next look
NAMED = 3
READ_A_DAY = 80  # texts for the model, at about a tenth of a cent each
MAX_TEXT = 6000
MAX_KNOWN = 60
MAX_TOKENS = 800
_DAY_S = 2 * 24 * 3600


@dataclass(frozen=True)
class Found:
    source_id: str  # the same one next time
    title: str
    url: str | None = None
    due_on: date | None = None
    project: str | None = None


@dataclass(frozen=True)
class Haul:
    open: list[Found]
    finished: frozenset[str] = frozenset()  # done over there, so done here
    name: str | None = None  # where it's from, if that isn't always the same


class Source(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def every(self) -> timedelta: ...
    async def look(self, now: datetime) -> Haul | None:
        """None: not connected, not now, or nothing new to read."""


class Finding:
    def __init__(
        self,
        factory: sessionmaker[Session],
        book: TaskBook,
        sources: Sequence[Source],
        *,
        note: Callable[[str, str, str], Awaitable[bool]],
        held: Callable[[], bool],
    ) -> None:
        """`held`: he's in a focus session, so it isn't mentioned; it's on the list all the same."""
        self._factory = factory
        self._book = book
        self.sources = sources
        self._note = note
        self._held = held
        self._looked: dict[int, datetime] = {}

    def _wanted(self) -> bool:
        with transaction(self._factory) as session:
            config = config_repo.get_config(session)
            return config is not None and not config.privacy_mode and switches.is_on(session, switches.FINDS)

    async def fire(self, now: datetime) -> None:
        if not await asyncio.to_thread(self._wanted):
            return
        new = []
        for source in self.sources:
            before = self._looked.get(id(source))
            if before is not None and now - before < source.every:
                continue
            self._looked[id(source)] = now
            try:
                haul = await source.look(now)
                if haul is not None and (line := await self._take(haul, haul.name or source.name, now)):
                    new.append(line)
            except Exception as err:  # the others can still be fine; the type only, errors can carry titles
                logger.warning("couldn't look for tasks in %s (%s)", source.name, type(err).__name__)
        if new and not self._held():
            await self._note("New tasks", " ".join(new), "tasks")

    async def _take(self, haul: Haul, name: str, now: datetime) -> str:
        await self._book.finish(name, haul.finished, now)
        titles: list[str] = []
        for found in haul.open:
            if len(titles) == AT_ONCE:
                break
            if not found.title.strip():
                continue
            task = await self._book.bring_in(
                found.title,
                now,
                source=name,
                source_id=found.source_id,
                source_url=found.url,
                due_on=found.due_on,
                project=found.project,
            )
            if task is not None:
                titles.append(task.title)
        if not titles:
            return ""
        more = f" and {len(titles) - NAMED} more" if len(titles) > NAMED else ""
        return f"From {name}: {', '.join(titles[:NAMED])}{more}."


# --- in running text


class Spotted(BaseModel):
    of: int = Field(description="The number of the text it's in")
    title: str
    due: str = Field(description="YYYY-MM-DD, or empty")


class Spotting(BaseModel):
    tasks: list[Spotted]


@cache
def _instructions() -> str:
    return (Path(__file__).parent / "finding.md").read_text(encoding="utf-8").strip()


def day_of(text: str) -> date | None:
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


class Reader:
    """Finds tasks in text, with the fast model."""

    def __init__(self, factory: sessionmaker[Session], redis: Redis, llm: StructuredLLM) -> None:
        self._factory = factory
        self._redis = redis
        self._llm = llm

    async def fresh(self, key: str) -> bool:
        """Whether it hasn't been read lately."""
        return not await self._redis.exists(f"finding:{key}")

    async def was_read(self, key: str, *, for_s: int) -> None:
        await self._redis.set(f"finding:{key}", "1", ex=for_s)

    async def spot(self, texts: Sequence[str], known: Sequence[str], now: datetime) -> list[Spotted] | None:
        """None: it couldn't be read now."""

        def read() -> tuple[str | None, str]:
            with transaction(self._factory) as session:
                config = config_repo.get_config(session)
                if config is None or config.privacy_mode:
                    return None, "UTC"
                return config.fast_model or config.default_model, config.timezone or "UTC"

        model, timezone = await asyncio.to_thread(read)
        today = now.astimezone(ZoneInfo(timezone)).date()
        if model is None or not texts or not await self._allowed(today, len(texts)):
            return None
        try:
            found = await self._llm.structured(
                _request(texts, known, today), model=model, max_tokens=MAX_TOKENS, output_format=Spotting
            )
        except LLMUnavailable as err:
            logger.warning("couldn't read for tasks (%s)", type(err).__name__)
            return None
        return [t for t in found.tasks if 1 <= t.of <= len(texts) and t.title.strip()]

    async def _allowed(self, today: date, more: int) -> bool:
        key = f"finding:read:{today}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incrby(key, more)
            pipe.expire(key, _DAY_S)
            count, _ = await pipe.execute()
        return int(count) <= READ_A_DAY


def _request(texts: Sequence[str], known: Sequence[str], today: date) -> ClaudeRequest:
    def flat(text: str) -> str:
        return text.replace("<", "(").replace(">", ")")

    parts = [f"Today is {today:%A} {today}."]
    if known:
        parts += ["<known>", *(f"- {flat(t)}" for t in known[:MAX_KNOWN]), "</known>"]
    parts += [f'<text number="{n}">\n{flat(text[:MAX_TEXT])}\n</text>' for n, text in enumerate(texts, 1)]
    return ClaudeRequest(
        system=[{"type": "text", "text": _instructions()}],
        messages=[{"role": "user", "content": "\n".join(parts)}],
    )
