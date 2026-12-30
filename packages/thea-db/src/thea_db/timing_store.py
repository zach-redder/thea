"""How long the last turns took, stage by stage, in Redis. Times and tool names only, never words."""

from __future__ import annotations

import json
from typing import Any, cast

from redis.asyncio import Redis

_KEY = "timings"
KEPT = 50


class TimingStore:
    """Expects a client created with decode_responses=True."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def add(self, entry: dict[str, Any]) -> None:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.lpush(_KEY, json.dumps(entry))
            pipe.ltrim(_KEY, 0, KEPT - 1)
            await pipe.execute()

    async def recent(self) -> list[dict[str, Any]]:
        """Newest first."""
        return [json.loads(r) for r in await cast(Any, self._redis.lrange(_KEY, 0, KEPT - 1))]
