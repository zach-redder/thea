"""Redis-backed short-term session state: the active conversation and its recent turns.

Separate from thea.memories, and safe to lose: Postgres (conversation_repo) is the
source of truth, and the agent rebuilds a session with replace_turns() on a miss.
Every key carries a TTL that's refreshed on use (docs/memory.md#short-term).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, cast

from redis.asyncio import Redis

SESSION_TTL_S = 24 * 60 * 60
DEFAULT_MAX_TURNS = 40
_CURRENT_KEY = "session:current"
# Longer than any idle window, so the failure count survives until the retry cap closes the conversation.
EXTRACTION_FAILURES_TTL_S = 7 * 24 * 60 * 60


@dataclass(frozen=True)
class Turn:
    role: str
    content: str


def _turns_key(session_id: int) -> str:
    return f"session:{session_id}"


def _meta_key(session_id: int) -> str:
    return f"session:{session_id}:meta"


class SessionStore:
    """Expects a client created with decode_responses=True."""

    def __init__(self, redis: Redis, *, ttl_s: int = SESSION_TTL_S, max_turns: int = DEFAULT_MAX_TURNS) -> None:
        self._redis = redis
        self._ttl_s = ttl_s
        self._max_turns = max_turns

    @property
    def max_turns(self) -> int:
        return self._max_turns

    async def ping(self) -> bool:
        return bool(await cast(Any, self._redis.ping()))

    async def get_turns(self, session_id: int) -> list[Turn] | None:
        """Recent turns oldest-first, or None when Redis has nothing (rebuild from Postgres)."""
        key = _turns_key(session_id)
        async with self._redis.pipeline(transaction=False) as pipe:
            pipe.exists(key)
            pipe.lrange(key, 0, -1)
            pipe.expire(key, self._ttl_s)
            exists, raw, _ = await pipe.execute()
        if not exists:
            # An empty list is stored as a marker key so "no turns yet" isn't a miss.
            return [] if await self._redis.exists(f"{key}:empty") else None
        return [Turn(**json.loads(item)) for item in raw]

    async def append_turn(self, session_id: int, turn: Turn) -> None:
        key = _turns_key(session_id)
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.rpush(key, json.dumps({"role": turn.role, "content": turn.content}))
            pipe.ltrim(key, -self._max_turns, -1)
            pipe.expire(key, self._ttl_s)
            pipe.delete(f"{key}:empty")
            await pipe.execute()

    async def drop_turns(self, session_id: int) -> None:
        key = _turns_key(session_id)
        await self._redis.delete(key, f"{key}:empty")

    async def replace_turns(self, session_id: int, turns: list[Turn]) -> None:
        key = _turns_key(session_id)
        recent = turns[-self._max_turns :]
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.delete(key, f"{key}:empty")
            if recent:
                pipe.rpush(key, *(json.dumps({"role": t.role, "content": t.content}) for t in recent))
                pipe.expire(key, self._ttl_s)
            else:
                pipe.set(f"{key}:empty", "1", ex=self._ttl_s)
            await pipe.execute()

    async def set_current(self, session_id: int, *, channel: str) -> None:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.set(_CURRENT_KEY, str(session_id), ex=self._ttl_s)
            pipe.hset(_meta_key(session_id), mapping={"channel": channel})
            pipe.expire(_meta_key(session_id), self._ttl_s)
            await pipe.execute()

    async def current_session(self) -> int | None:
        value = await self._redis.get(_CURRENT_KEY)
        return None if value is None else int(value)

    async def clear_current(self) -> None:
        await self._redis.delete(_CURRENT_KEY)

    async def get_meta(self, session_id: int) -> dict[str, str]:
        return cast(dict[str, str], await cast(Any, self._redis.hgetall(_meta_key(session_id))))

    async def add_remark(self, session_id: int, text: str, *, outside: bool = False) -> None:
        """Something she said there unasked."""
        key = f"session:{session_id}:{'reports' if outside else 'remarks'}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.sadd(key, text)
            pipe.expire(key, self._ttl_s)
            await pipe.execute()

    async def remarks(self, session_id: int) -> set[str]:
        key = f"session:{session_id}:remarks"
        async with self._redis.pipeline(transaction=False) as pipe:
            pipe.smembers(key)
            pipe.expire(key, self._ttl_s)
            found, _ = await pipe.execute()
        return set(found)

    async def reports(self, session_id: int) -> set[str]:
        key = f"session:{session_id}:reports"
        async with self._redis.pipeline(transaction=False) as pipe:
            pipe.smembers(key)
            pipe.expire(key, self._ttl_s)
            found, _ = await pipe.execute()
        return set(found)

    async def record_extraction_failure(self, session_id: int) -> int:
        """Count failed memory passes for a conversation, so a permanent failure can't retry forever."""
        key = f"session:{session_id}:extract_failures"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, EXTRACTION_FAILURES_TTL_S)
            count, _ = await pipe.execute()
        return int(count)

    async def get_tools(self, session_id: int, *, idle_s: int | None = None) -> list[str] | None:
        """The tool names chosen for this conversation, or None if not chosen yet (or lost with Redis).

        `idle_s`: also None when nobody has asked for that long, so they can be chosen again.
        """
        key = f"session:{session_id}:tools"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.get(key)
            pipe.ttl(key)
            raw, left = await pipe.execute()
        if raw is None or (idle_s is not None and self._ttl_s - left > idle_s):
            return None
        await self._redis.expire(key, self._ttl_s)
        return list(json.loads(raw))

    async def set_tools(self, session_id: int, names: list[str]) -> None:
        await self._redis.set(f"session:{session_id}:tools", json.dumps(names), ex=self._ttl_s)
