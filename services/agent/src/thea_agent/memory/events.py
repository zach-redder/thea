"""Turns each finished day on a connected account into one memory (docs/memory.md#account-derived-memory).

A day is looked at once, an hour after it ends in Zach's timezone. Redis keeps how far each account
has got, so a memory Zach deletes doesn't come back; the database check covers Redis losing its place.
Days when privacy_mode was on are skipped for good, not caught up later.
These skip the writer's similarity merge: "merged #12" and "merged #13" read alike but are two events.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.memory.operations import MemoryOp
from thea_agent.memory.writer import MemoryWriter
from thea_agent.runtime.context_builder import clean_memory_text
from thea_db.awareness_store import AwarenessStore
from thea_db.db import transaction
from thea_db.repositories import config_repo, memory_repo, mode_repo, tool_repo

SETTLE = timedelta(hours=1)  # providers take a moment to index what happened just before midnight
MAX_CATCH_UP_DAYS = 7
SALIENCE = 2  # useful when it comes up, below anything Zach said
_ONE_DAY = timedelta(days=1)


class Feed(Protocol):
    @property
    def source(self) -> str: ...
    @property
    def group(self) -> str: ...
    @property
    def needs_connection(self) -> bool: ...
    @property
    def configured(self) -> bool: ...

    async def on_day(self, begin: datetime, end: datetime) -> str | None:
        """What happened, in text only Zach wrote (memories outlive the fence around tool results). None if nothing."""


class EventSync:
    def __init__(
        self, feed: Feed, writer: MemoryWriter, session_factory: sessionmaker[Session], progress: AwarenessStore
    ) -> None:
        self._feed = feed
        self._writer = writer
        self._factory = session_factory
        self._progress = progress

    def _read(self) -> tuple[bool, bool, ZoneInfo]:
        with transaction(self._factory) as session:
            group = tool_repo.tool_groups(session).get(self._feed.group)
            config = config_repo.get_config(session)
        on = group is not None and group.enabled and (group.connected or not self._feed.needs_connection)
        private = config is not None and config.privacy_mode
        return on, private, ZoneInfo((config.timezone if config else None) or "UTC")

    async def run(self, now: datetime) -> None:
        if not self._feed.configured:
            return
        on, private, tz = await asyncio.to_thread(self._read)
        if private:
            await self._progress.mark_remembered(self._feed.source, now.astimezone(tz).date())
            return
        if not on:
            return
        last = (now - SETTLE).astimezone(tz).date() - _ONE_DAY
        done = await self._progress.remembered_through(self._feed.source)
        day = max(done + _ONE_DAY, last - (MAX_CATCH_UP_DAYS - 1) * _ONE_DAY) if done else last
        while day <= last:
            begin, end = datetime.combine(day, time(), tz), datetime.combine(day + _ONE_DAY, time(), tz)
            text = (
                None if await asyncio.to_thread(self._unremembered, begin, end) else await self._feed.on_day(begin, end)
            )
            if text:
                await self._remember(clean_memory_text(text), day, now)
            await self._progress.mark_remembered(self._feed.source, day)
            day += _ONE_DAY

    def _unremembered(self, begin: datetime, end: datetime) -> bool:
        with transaction(self._factory) as session:
            return mode_repo.unremembered_between(session, begin, end)

    async def _remember(self, content: str, day: date, now: datetime) -> None:
        source = f"{memory_repo.ACCOUNT_SOURCE}{self._feed.source}"
        at = datetime.combine(day, time(12), UTC)
        vectors = await self._writer.embed([MemoryOp(op="remember", content=content)])

        def store() -> None:
            with transaction(self._factory) as session:
                config = config_repo.get_config(session)
                if config is not None and config.privacy_mode:  # switched on since the run began
                    return
                if memory_repo.has_from(session, source, at):  # any status: forgotten stays forgotten
                    return
                memory_repo.insert_memory(
                    session,
                    content=content,
                    embedding=vectors.get(content),
                    occurred_at=at,
                    source=source,
                    salience=SALIENCE,
                    created_at=now,
                )

        await asyncio.to_thread(store)
