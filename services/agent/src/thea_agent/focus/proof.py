"""Whether a task is really done, for a hardcore session (docs/focus.md).

While one is on, the last look at the work is kept in memory: by the time he checks the task off, THEA's own page is in
front. It goes to Claude once, with the time and the rest, and is forgotten when the session ends.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.browser import BrowserLink
from thea_agent.focus.tasks import Task
from thea_agent.integrations.google_calendar import Event
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime import switches
from thea_agent.runtime.context_builder import ClaudeRequest, clean_awareness_text
from thea_db.db import transaction
from thea_db.repositories import config_repo, focus_repo
from thea_db.repositories.config_repo import ConfigSnapshot
from thea_db.repositories.focus_repo import SessionRow, Use

logger = logging.getLogger(__name__)

DEADLINE_S = 25.0
MAX_TOKENS = 2000  # it thinks first
PAGES = 3
BEGINNING, ENDING = 1500, 3500  # of a page: how far a text got shows at its end
PLACES = 12
EARLIER = timedelta(days=60)
AHEAD = timedelta(hours=12)
UNGUESSED = 30  # minutes, for a task without a guess, when nobody can judge


class Check(BaseModel):
    done: bool
    why: str = Field(description="What's missing, in one short sentence. Empty if it's done")


@dataclass(frozen=True)
class _Page:
    title: str
    url: str
    text: str
    at: datetime


@dataclass(frozen=True)
class Sitting:
    """What the session itself knows."""

    row: SessionRow
    drifted: int  # distractions kept out
    brought_back: int


@cache
def _instructions() -> str:
    return (Path(__file__).parent / "proof.md").read_text(encoding="utf-8").strip()


class Proof:
    def __init__(
        self,
        factory: sessionmaker[Session],
        llm: StructuredLLM,
        browser: BrowserLink,
        *,
        glance: Callable[[], Awaitable[str | None]],
        events: Callable[[datetime, datetime], Awaitable[list[Event]]],
    ) -> None:
        self._factory = factory
        self._llm = llm
        self._browser = browser
        self._glance = glance
        self._events = events
        self._pages: dict[str, _Page] = {}
        self._picture: str | None = None

    def forget(self) -> None:
        self._pages.clear()
        self._picture = None

    async def look(self, page: bool, now: datetime) -> None:
        """At the work that's in front."""
        if not await asyncio.to_thread(self._may_look):
            self.forget()
            return
        if page and (seen := await self._browser.read()) is not None:
            self._pages.pop(seen.url, None)  # the newest last
            self._pages[seen.url] = _Page(seen.title, seen.url, seen.text, now)
            while len(self._pages) > PAGES:
                del self._pages[next(iter(self._pages))]
        self._picture = await self._glance() or self._picture

    async def appointment(self, on: SessionRow, now: datetime, *, ahead: timedelta) -> str | None:
        """What he has to leave for: it begins soon, or began since the session did."""
        for title, start, end in _timed(await self._read(on.started_at, now + ahead)):
            if on.started_at < start <= now + ahead and end > now:
                return title
        return None

    async def _read(self, begin: datetime, end: datetime) -> list[Event]:
        try:
            return await self._events(begin, end)
        except Exception as err:  # without a calendar there are no appointments
            logger.warning("couldn't read the calendar (%s)", type(err).__name__)
            return []

    async def check(self, task: Task, session: Sitting, now: datetime, said: str | None) -> Check:
        def read() -> tuple[ConfigSnapshot | None, list[Use], int]:
            with transaction(self._factory) as db:
                before = focus_repo.time_on(db, task.id, since=now - EARLIER, besides=session.row.id)
                return config_repo.get_config(db), focus_repo.uses(db, session.row.id), before

        config, uses, before = await asyncio.to_thread(read)
        if not await asyncio.to_thread(self._may_look):  # switched off since it was seen
            self.forget()
        minutes = round((now - session.row.started_at).total_seconds() / 60)
        model = config.default_model if config is not None and not config.privacy_mode else None
        if config is not None and model is not None:
            events = _timed(await self._read(now, now + AHEAD))
            request = self._request(task, session, uses, minutes, before // 60, events, config, now, said)
            try:
                async with asyncio.timeout(DEADLINE_S):
                    found = await self._llm.structured(request, model=model, max_tokens=MAX_TOKENS, output_format=Check)
                return Check(done=found.done, why=" ".join(found.why.split())[:240])
            except (LLMUnavailable, TimeoutError) as err:
                logger.warning("couldn't judge whether it's done (%s)", type(err).__name__)
        # Nobody to judge it: he isn't kept in for that, but he isn't let out for it either.
        needed = max(5, (task.minutes or UNGUESSED * 2) // 2)
        if minutes + before // 60 >= needed:
            return Check(done=True, why="")
        return Check(done=False, why=f"I can't look at it right now, and {minutes} min is short for this.")

    def _may_look(self) -> bool:
        """The switch for seeing what's in the window covers its text too, and private mode everything."""
        with transaction(self._factory) as session:
            config = config_repo.get_config(session)
            return config is not None and not config.privacy_mode and switches.is_on(session, switches.LOOKS)

    def _request(
        self,
        task: Task,
        session: Sitting,
        uses: Sequence[Use],
        minutes: int,
        before: int,
        events: Sequence[Appointment],
        config: ConfigSnapshot,
        now: datetime,
        said: str | None,
    ) -> ClaudeRequest:
        zone = ZoneInfo(config.timezone or "UTC")
        row = session.row
        about = [task.title, *(m for m in (task.notes, task.project and f"for {task.project}") if m)]
        end = f", planned until {row.until_at.astimezone(zone):%H:%M}" if row.until_at else ""
        parts = [
            f"<task>{clean_awareness_text('; '.join(about), 600)}</task>",
            f"It should take: {f'about {task.minutes} min' if task.minutes else 'not said'}",
            f"This session: {minutes} min so far{end}, {len(row.task_ids)} task{'' if len(row.task_ids) == 1 else 's'}",
            f"Earlier sessions with this task: {before} min",
            f"{session.drifted} distraction{'' if session.drifted == 1 else 's'} kept out, "
            f"{session.brought_back} brought back as fitting",
            "<time_spent_in>",
            *(f"- {_minutes(u)} min: {clean_awareness_text(u.title or u.target, 160)}" for u in uses[:PLACES]),
            "</time_spent_in>",
            f'<coming_up now="{now.astimezone(zone):%H:%M}">',
            *(f"- {start.astimezone(zone):%H:%M} {clean_awareness_text(title, 120)}" for title, start, _ in events[:5]),
            "</coming_up>",
        ]
        for page in self._pages.values():
            ago = max(0, round((now - page.at).total_seconds() / 60))
            text = page.text if len(page.text) <= BEGINNING + ENDING else (
                f"{page.text[:BEGINNING]}\n[...]\n{page.text[-ENDING:]}"
            )  # fmt: skip
            parts += [f'<page seen="{ago} min ago">', _flat(f"{page.title}\n{text}"), "</page>"]
        parts.append(f"<they_say>{_flat(said or 'Done.')[:600]}</they_say>")
        words = "\n".join(parts)
        content: Any = words
        if self._picture is not None:
            source = {"type": "base64", "media_type": "image/jpeg", "data": self._picture}
            content = [
                {"type": "image", "source": source},
                {"type": "text", "text": f"The picture is the window with the work, as last seen.\n{words}"},
            ]
        return ClaudeRequest(
            system=[{"type": "text", "text": _instructions()}], messages=[{"role": "user", "content": content}]
        )


def _minutes(use: Use) -> int:
    return max(1, use.seconds // 60)


Appointment = tuple[str, datetime, datetime]


def _timed(events: Sequence[Event]) -> list[Appointment]:
    return [
        (e.title, e.start, e.end)
        for e in events
        if isinstance(e.start, datetime) and isinstance(e.end, datetime) and not e.declined and not e.free
    ]


def _flat(text: str) -> str:
    return text.replace("<", "(").replace(">", ")")
