"""The transcript that's running, in Redis: when it began, and each sentence with its time. Text only."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, cast

from redis.asyncio import Redis

_STARTED = "transcript:started"
_LINES = "transcript:lines"
_TTL_S = 24 * 3600  # only for a transcript nobody could save


class TranscriptStore:
    """Expects a client created with decode_responses=True."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def started(self) -> datetime | None:
        raw = await self._redis.get(_STARTED)
        return datetime.fromisoformat(str(raw)) if raw else None

    async def start(self, at: datetime) -> bool:
        """False if one is already running."""
        if not await self._redis.set(_STARTED, at.isoformat(), nx=True, ex=_TTL_S):
            return False
        await self._redis.delete(_LINES)
        return True

    async def add(self, text: str, at: datetime) -> None:
        await cast(Any, self._redis.rpush(_LINES, json.dumps({"at": at.isoformat(), "text": text})))
        await self._redis.expire(_LINES, _TTL_S)

    async def lines(self) -> list[tuple[datetime, str]]:
        """In the order they were said, not the order they arrived."""
        rows = [json.loads(r) for r in await cast(Any, self._redis.lrange(_LINES, 0, -1))]
        return sorted((datetime.fromisoformat(r["at"]), str(r["text"])) for r in rows)

    async def clear(self) -> None:
        await self._redis.delete(_STARTED, _LINES)
