"""Sign-ins in progress: OAuth `state` -> PKCE verifier, in Redis. Each works once and expires quickly."""

from __future__ import annotations

from redis.asyncio import Redis

STATE_TTL_S = 10 * 60


class OAuthStateStore:
    """Expects a client created with decode_responses=True."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def put(self, provider: str, state: str, verifier: str) -> None:
        await self._redis.set(f"oauth:{provider}:{state}", verifier, ex=STATE_TTL_S)

    async def take(self, provider: str, state: str) -> str | None:
        """The verifier for a sign-in we started, or None. Read and delete are one step, so a replay finds nothing."""
        found = await self._redis.getdel(f"oauth:{provider}:{state}")
        return None if found is None else str(found)
