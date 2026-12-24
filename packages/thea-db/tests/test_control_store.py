"""Approvals and the emergency stop: shared state between the turn loop and the API, in Redis."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from redis import Redis
from redis.asyncio import Redis as AsyncRedis

from thea_db.control_store import ControlStore, PendingApproval

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)


@pytest.fixture
async def control(redis_url: str, redis_client: Redis) -> AsyncIterator[ControlStore]:
    client = AsyncRedis.from_url(redis_url, decode_responses=True)
    yield ControlStore(client)
    await client.aclose()


def pending(approval_id: str = "a1") -> PendingApproval:
    return PendingApproval(
        id=approval_id,
        session_id=7,
        tool="calendar_create_event",
        summary="Add 'Dentist' on Fri 9 Jan 10:00",
        arguments={"title": "Dentist"},
        expires_at=NOW + timedelta(minutes=2),
    )


async def test_the_first_decision_wins(control: ControlStore) -> None:
    await control.open_approval(pending())
    assert [p.id for p in await control.pending_approvals(NOW)] == ["a1"]
    assert await control.pending_approvals(NOW + timedelta(minutes=3)) == []  # past its window
    assert await control.decide("a1", "approved") is True
    assert await control.decide("a1", "denied") is False  # too late: already decided
    assert await control.decision("a1") == "approved"
    assert await control.pending_approvals(NOW) == []


async def test_unknown_approvals_cant_be_decided(control: ControlStore) -> None:
    assert await control.decide("nope", "approved") is False


async def test_approval_keys_expire(control: ControlStore, redis_client: Redis) -> None:
    await control.open_approval(pending("a2"))
    assert redis_client.ttl("approval:a2") > 0


async def test_stop_is_seen_only_by_work_that_started_before_it(control: ControlStore) -> None:
    assert await control.stopped_since(NOW) is False
    await control.request_stop(NOW + timedelta(seconds=5))
    assert await control.stopped_since(NOW) is True  # a turn that began earlier must halt
    assert await control.stopped_since(NOW + timedelta(seconds=10)) is False  # a later turn runs
