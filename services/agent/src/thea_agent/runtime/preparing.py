"""Has things open before he starts: the project and the notes for what's next on the calendar (ADR 0028).

Only for events he made himself, only at the PC, a quarter of an hour ahead. She searches for the words of the
title, and the model picks from what was found, by number, so it can't open anything else. Nothing that came from a
download is on the list. If nothing clearly fits, nothing happens.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path, PureWindowsPath
from typing import Literal, Protocol

from pydantic import BaseModel, Field
from redis.asyncio import Redis

from thea_agent.integrations.google_calendar import Event
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime import switches
from thea_agent.runtime.companion import MAX_REMARK_CHARS, Companion
from thea_agent.runtime.context_builder import ClaudeRequest, clean_awareness_text
from thea_agent.runtime.persona_guard import find_banned
from thea_agent.tools.registry import ToolFailure
from thea_contracts import Caution, DesktopAction, DesktopResult
from thea_db.db import transaction

logger = logging.getLogger(__name__)

SOONEST, LATEST = timedelta(minutes=3), timedelta(minutes=16)
LOOK_AGAIN = timedelta(minutes=4)  # the calendar isn't asked every minute
SEARCH_S, OPEN_S = 15.0, 20.0
MAX_WORDS, MAX_FOUND, MAX_OPENED = 3, 25, 2
MAX_TOKENS = 200
READY = "I've opened what you'll want for what's next."
_COMMON = frozenset(
    "with from about call meeting meet session work working time start begin prep prepare review check doing finish "
    "write writing read reading study studying plan planning "
    "talk catch lunch dinner breakfast coffee break weekly daily today tomorrow".split()
)
_FOREIGN = re.compile(r"[\\/](downloads|te?mp|program files[^\\/]*|windows|programdata)([\\/]|$)|\.zip$", re.IGNORECASE)
_A_PATH = re.compile(r"^[A-Za-z]:\\")


class Pick(BaseModel):
    open: list[int] = Field(description="Numbers from the list, best first. Empty if nothing clearly belongs")
    say: str = Field(description="What you say as it opens, or empty")


class Link(Protocol):
    def allows(self, action: DesktopAction) -> bool: ...

    async def ask(
        self,
        action: DesktopAction,
        arguments: dict[str, object],
        *,
        since: datetime,
        limit_s: float,
        caution: Caution = ...,
    ) -> DesktopResult | Literal["stopped", "timeout"]: ...


@cache
def _instructions() -> str:
    return (Path(__file__).parent / "prompts" / "preparing.md").read_text(encoding="utf-8").strip()


def words_of(title: str) -> list[str]:
    """The ones worth searching for, longest first: they say the most."""
    words = {w for w in re.findall(r"[\w']+", title.casefold()) if len(w) >= 4 and w not in _COMMON}
    return sorted(words, key=lambda w: (-len(w), w))[:MAX_WORDS]


def rank(paths: Sequence[str], words: Sequence[str]) -> list[str]:
    """What has most of the words, and is nearest to the top of a drive, first."""

    def order(path: str) -> tuple[int, int, str]:
        parts = PureWindowsPath(path)
        return -sum(w in parts.name.casefold() for w in words), len(parts.parts), path

    own = {p for p in paths if _A_PATH.match(p) and not _FOREIGN.search(p)}
    return sorted(own, key=order)[:MAX_FOUND]


async def find_files(link: Link, places: Sequence[str], words: Sequence[str], now: datetime) -> list[str]:
    """What has one of these words in its name, on his PC."""

    async def one(place: str, word: str) -> list[str]:
        arguments: dict[str, object] = {"do": "search", "path": place, "name": word}
        try:
            result = await link.ask(DesktopAction.FILES, arguments, since=now, limit_s=SEARCH_S, caution=Caution.NONE)
        except ToolFailure:
            return []
        return [] if isinstance(result, str) or result.status != "done" else result.output.splitlines()

    found = await asyncio.gather(*(one(place, word) for place in places for word in words))
    return [line.strip() for lines in found for line in lines]


async def open_on_pc(link: Link, target: str, now: datetime, kind: str | None = None) -> bool:
    kind = kind or ("url" if target.startswith("https://") else "file")
    try:
        result = await link.ask(
            DesktopAction.OPEN, {"kind": kind, "target": target}, since=now, limit_s=OPEN_S, caution=Caution.NONE
        )
    except ToolFailure:  # the app only opens folders and documents, and says so
        return False
    return not isinstance(result, str) and result.status == "done"


class Preparing:
    def __init__(
        self,
        companion: Companion,
        redis: Redis,
        llm: StructuredLLM,
        link: Link,
        *,
        calendar: Callable[[datetime, datetime], Awaitable[list[Event]]],
        places: Callable[[], Sequence[str]],
    ) -> None:
        """`places`: where to look, like his home folder and the other drives."""
        self._companion = companion
        self._redis = redis
        self._llm = llm
        self._link = link
        self._calendar = calendar
        self._places = places
        self._looked: datetime | None = None

    async def fire(self, now: datetime) -> None:
        companion = self._companion
        if not companion.here or await companion.busy():
            return
        if not (self._link.allows(DesktopAction.FILES) and self._link.allows(DesktopAction.OPEN)):
            return
        if self._looked is not None and now - self._looked < LOOK_AGAIN:
            return
        situation = await companion.situation(now)
        if situation is None or not await asyncio.to_thread(self._wanted):
            return
        self._looked = now
        event = await self._next(now)
        model = situation.config.fast_model or situation.config.default_model
        if event is None or model is None or not (words := words_of(event.title)):
            return
        if not await companion.reception.allows("prepared", now):
            return
        found = rank(await find_files(self._link, self._places(), words, now), words)
        pick = await self._pick(event, found, now, model) if found else None
        if pick is None or not companion.here or await companion.busy():
            return
        chosen = [found[n - 1] for n in dict.fromkeys(pick.open) if 1 <= n <= len(found)][:MAX_OPENED]
        opened = [path for path in chosen if await open_on_pc(self._link, path, now)]
        if not opened:
            return
        text = " ".join(pick.say.split())
        if not text or len(text) > MAX_REMARK_CHARS or find_banned(text):
            text = READY
        await companion.bring_up(text, "prepared", situation.config, now)

    def _wanted(self) -> bool:
        with transaction(self._companion.factory) as session:
            return switches.is_on(session, switches.PREPARES)

    async def _next(self, now: datetime) -> Event | None:
        for event in await self._calendar(now + SOONEST, now + LATEST):
            if not event.own or event.declined or not isinstance(event.start, datetime):
                continue
            if not SOONEST <= event.start - now <= LATEST:  # under way already
                continue
            name = hashlib.sha256(f"{event.start.isoformat()} {event.title}".encode()).hexdigest()[:16]
            if await self._redis.set(f"prepared:{name}", "1", nx=True, ex=24 * 3600):
                return event
        return None

    async def _pick(self, event: Event, found: list[str], now: datetime, model: str) -> Pick | None:
        assert isinstance(event.start, datetime)
        minutes = round((event.start - now).total_seconds() / 60)
        request = ClaudeRequest(
            system=[{"type": "text", "text": _instructions()}],
            messages=[
                {
                    "role": "user",
                    "content": "\n".join(
                        [
                            f"<event>{clean_awareness_text(event.title)}, in {minutes} minutes</event>",
                            "<found>",
                            *(f"{n}. {clean_awareness_text(path)}" for n, path in enumerate(found, 1)),
                            "</found>",
                        ]
                    ),
                }
            ],
        )
        try:
            return await self._llm.structured(request, model=model, max_tokens=MAX_TOKENS, output_format=Pick)
        except LLMUnavailable as err:
            logger.warning("couldn't get things ready: %s", err)
            return None
