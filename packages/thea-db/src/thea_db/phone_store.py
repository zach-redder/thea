"""The phone's latest context in Redis: each field with when it was last sent and since when it's been true."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from redis.asyncio import Redis

_KEY = "phone:context"
_TTL_S = 24 * 3600


@dataclass(frozen=True)
class Reading:
    value: Any
    at: datetime  # last sent
    since: datetime  # first sent with this value


class PhoneStore:
    """Expects a client created with decode_responses=True."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def read(self) -> dict[str, Reading]:
        raw = await cast(Any, self._redis.hgetall(_KEY))
        found = {}
        for name, payload in raw.items():
            data = json.loads(payload)
            at, since = (datetime.fromisoformat(data[k]) for k in ("at", "since"))
            found[str(name)] = Reading(data["value"], at, since)
        return found

    async def update(self, fields: Mapping[str, Any], *, at: datetime) -> None:
        """Only what was sent changes; None clears a field."""
        before = await self.read()
        async with self._redis.pipeline(transaction=True) as pipe:
            for name, value in fields.items():
                if value is None:
                    pipe.hdel(_KEY, name)
                    continue
                old = before.get(name)
                since = old.since if old and old.value == value else at
                payload = {"value": value, "at": at.isoformat(), "since": since.isoformat()}
                pipe.hset(_KEY, name, json.dumps(payload))
            pipe.expire(_KEY, _TTL_S)
            await pipe.execute()

    async def clear(self) -> None:
        await self._redis.delete(_KEY)
