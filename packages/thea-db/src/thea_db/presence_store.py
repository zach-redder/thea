"""Which room they were last noticed in, in Redis. Fades after 15 minutes: people move."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from redis.asyncio import Redis

_KEY = "presence"
TTL_S = 15 * 60


@dataclass(frozen=True)
class Presence:
    room: str
    since: datetime
    seen_at: datetime
    source: str  # what noticed: "voice", "home"


class PresenceStore:
    """Expects a client created with decode_responses=True."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def read(self) -> Presence | None:
        raw = await cast(Any, self._redis.get(_KEY))
        if raw is None:
            return None
        data = json.loads(raw)
        since, seen = (datetime.fromisoformat(data[k]) for k in ("since", "seen_at"))
        return Presence(data["room"], since, seen, data["source"])

    async def noticed(self, room: str, *, at: datetime, source: str) -> None:
        before = await self.read()
        since = before.since if before and before.room.casefold() == room.casefold() else at
        payload = {"room": room, "since": since.isoformat(), "seen_at": at.isoformat(), "source": source}
        await self._redis.set(_KEY, json.dumps(payload), ex=TTL_S)

    async def clear(self) -> None:
        await self._redis.delete(_KEY)
