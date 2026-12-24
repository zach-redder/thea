"""Pages a conversation has been shown by a web search, in Redis. Only these may be opened later."""

from __future__ import annotations

from typing import Any, cast

from redis.asyncio import Redis

from thea_db.session_store import SESSION_TTL_S


class LinkStore:
    """Expects a client created with decode_responses=True."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def add(self, session_id: int, urls: list[str]) -> None:
        if not urls:
            return
        key = f"session:{session_id}:links"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.sadd(key, *urls)
            pipe.expire(key, SESSION_TTL_S)
            await pipe.execute()

    async def has(self, session_id: int, url: str) -> bool:
        return bool(await cast(Any, self._redis.sismember(f"session:{session_id}:links", url)))
