"""Redis session store against the real test Redis (DB 15). Synthetic data only."""

from collections.abc import AsyncIterator

import pytest
from redis import Redis
from redis.asyncio import Redis as AsyncRedis

from thea_db.session_store import SESSION_TTL_S, SessionStore, Turn

pytestmark = pytest.mark.integration


@pytest.fixture
async def store(redis_url: str, redis_client: Redis) -> AsyncIterator[SessionStore]:
    # redis_client flushes the test DB before and after; the store gets its own async client.
    client = AsyncRedis.from_url(redis_url, decode_responses=True)
    try:
        yield SessionStore(client, max_turns=4)
    finally:
        await client.aclose()


async def test_missing_session_is_a_miss_not_empty(store: SessionStore) -> None:
    assert await store.get_turns(1) is None


async def test_append_and_read_turns_in_order(store: SessionStore, redis_client: Redis) -> None:
    await store.append_turn(7, Turn(role="user", content="hi"))
    await store.append_turn(7, Turn(role="assistant", content="hey"))

    assert await store.get_turns(7) == [Turn("user", "hi"), Turn("assistant", "hey")]
    ttl = redis_client.ttl("session:7")
    assert 0 < ttl <= SESSION_TTL_S


async def test_turn_buffer_keeps_only_the_most_recent(store: SessionStore) -> None:
    for i in range(6):
        await store.append_turn(1, Turn(role="user" if i % 2 == 0 else "assistant", content=str(i)))
    assert [t.content for t in await store.get_turns(1) or []] == ["2", "3", "4", "5"]


async def test_replace_turns_rebuilds_after_a_redis_miss(store: SessionStore) -> None:
    turns = [Turn("user", f"m{i}") for i in range(6)]
    await store.replace_turns(3, turns)
    assert [t.content for t in await store.get_turns(3) or []] == ["m2", "m3", "m4", "m5"]

    await store.replace_turns(3, [])
    assert await store.get_turns(3) == []


async def test_reading_refreshes_the_ttl(store: SessionStore, redis_client: Redis) -> None:
    await store.append_turn(2, Turn("user", "x"))
    redis_client.expire("session:2", 10)
    await store.get_turns(2)
    assert redis_client.ttl("session:2") > 10


async def test_current_session_pointer_and_meta(store: SessionStore, redis_client: Redis) -> None:
    assert await store.current_session() is None
    await store.set_current(5, channel="phone")
    assert await store.current_session() == 5
    assert await store.get_meta(5) == {"channel": "phone"}
    assert 0 < redis_client.ttl("session:5:meta") <= SESSION_TTL_S

    await store.clear_current()
    assert await store.current_session() is None


async def test_ping(store: SessionStore) -> None:
    assert await store.ping() is True


async def test_private_marker_outlives_the_session_window(store: SessionStore, redis_client: Redis) -> None:
    assert await store.is_private(5) is False
    await store.mark_private(5)
    assert await store.is_private(5) is True
    assert redis_client.ttl("session:5:private") > 24 * 60 * 60


async def test_extraction_attempts_count_up_and_expire(store: SessionStore, redis_client: Redis) -> None:
    assert await store.record_extraction_failure(9) == 1
    assert await store.record_extraction_failure(9) == 2
    assert redis_client.ttl("session:9:extract_failures") > 0
