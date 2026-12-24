"""What THEA knows without being asked: short lines from background syncs, kept in Redis.

Each source (github, calendar, ...) replaces its own lines on every sync; lines expire so a stalled
sync goes quiet rather than reporting stale news. The turn loop renders them into the live block
(after the cache breakpoint). The lines carry outside content, so they're fenced as data there.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, cast

from redis.asyncio import Redis

_INDEX = "awareness:sources"
MAX_LINES_PER_SOURCE = 8


@dataclass(frozen=True)
class Awareness:
    source: str
    lines: list[str]
    synced_at: datetime


class AwarenessStore:
    """Expects a client created with decode_responses=True."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def publish(self, source: str, lines: list[str], *, at: datetime, ttl_s: int) -> None:
        payload = json.dumps({"lines": lines[:MAX_LINES_PER_SOURCE], "at": at.isoformat()})
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.set(f"awareness:{source}", payload, ex=ttl_s)
            pipe.sadd(_INDEX, source)
            await pipe.execute()

    async def clear(self, source: str) -> None:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.delete(f"awareness:{source}")
            pipe.srem(_INDEX, source)
            await pipe.execute()

    async def publish_tiles(self, source: str, tiles: list[dict[str, str]], *, ttl_s: int) -> None:
        """The dashboard's view of a source's projects; never shown to the model."""
        await self._redis.set(f"tiles:{source}", json.dumps(tiles), ex=ttl_s)

    async def clear_tiles(self, source: str) -> None:
        await self._redis.delete(f"tiles:{source}")

    async def tiles(self, sources: Sequence[str]) -> list[dict[str, str]]:
        found = await self._redis.mget([f"tiles:{s}" for s in sources])
        return [tile for raw in found if raw is not None for tile in json.loads(str(raw))]

    async def remembered_through(self, source: str) -> date | None:
        """The last day whose events were turned into a memory (or had none)."""
        raw = await self._redis.get(f"remembered:{source}")
        return date.fromisoformat(str(raw)) if raw else None

    async def mark_remembered(self, source: str, day: date) -> None:
        await self._redis.set(f"remembered:{source}", day.isoformat())

    async def current(self) -> list[Awareness]:
        out = []
        for source in sorted(await cast(Any, self._redis.smembers(_INDEX))):
            raw = await self._redis.get(f"awareness:{source}")
            if raw is None:
                continue
            data = json.loads(str(raw))
            out.append(Awareness(source, list(data["lines"]), datetime.fromisoformat(data["at"])))
        return out
