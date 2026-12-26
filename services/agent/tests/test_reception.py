"""Learning when to be quiet, from which remarks he answers and which he ignores."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from random import Random
from typing import Any

import pytest
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.runtime.reception import LEAST, Reception
from thea_db.models.thea import Config

pytestmark = pytest.mark.integration
NOON = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)  # 12:00 in New York
MINUTE, HOUR, DAY = timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)


@pytest.fixture
async def reception(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any
) -> AsyncIterator[Reception]:
    db_session.execute(insert(Config).values(name="T", timezone="America/New_York"))
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    yield Reception(db_session_factory, redis, rng=Random(4))  # noqa: S311 -- the same every run
    await redis.aclose()


async def remark(reception: Reception, at: datetime, *, answered: bool, kind: str = "thought") -> None:
    await reception.said(kind, at)
    if answered:
        await reception.heard("Ha, true", at + MINUTE)
    await reception.settle(at + 5 * MINUTE)


async def test_what_is_ignored_comes_up_less_and_recovers_when_answered(reception: Reception) -> None:
    assert await reception.willing("thought", NOON) == 1
    for i in range(12):
        await remark(reception, NOON + i * HOUR / 4, answered=False)
    low = await reception.willing("thought", NOON + 4 * HOUR)
    assert LEAST <= low < 0.5
    for i in range(12):
        await remark(reception, NOON + DAY + i * HOUR / 4, answered=True)
    assert await reception.willing("thought", NOON + DAY + 4 * HOUR) == 1


async def test_only_that_kind_and_that_part_of_the_day_get_quieter(reception: Reception) -> None:
    for i in range(12):
        await remark(reception, NOON + i * DAY, answered=False)
    later = NOON + 12 * DAY
    assert await reception.willing("thought", later + 9 * HOUR) < 1  # the kind, whenever
    assert await reception.willing("back", later) < 1  # the time of day, whatever it is
    assert await reception.willing("back", later + 9 * HOUR) == 1


async def test_words_long_after_a_remark_are_not_an_answer_to_it(reception: Reception) -> None:
    await reception.said("back", NOON)
    await reception.heard("What's the weather?", NOON + 4 * MINUTE)
    [seen] = (await reception.learned(NOON)).remarks
    assert (seen.kind, seen.answered, seen.ignored) == ("back", 0, 1)


async def test_not_now_counts_more_and_buys_an_hour_of_silence(reception: Reception) -> None:
    await reception.heard("not now", NOON)  # about something else
    assert not await reception.quiet()
    await reception.said("thought", NOON)
    await reception.heard("Not now, please.", NOON + MINUTE / 2)
    assert await reception.quiet()
    [seen] = (await reception.learned(NOON)).remarks
    assert (seen.answered, seen.ignored) == (0, 3)


async def test_a_stop_in_the_middle_of_a_remark_is_the_same(reception: Reception) -> None:
    await reception.stopped(NOON)
    assert not await reception.quiet()
    await reception.said("thought", NOON)
    await reception.stopped(NOON + MINUTE / 3)
    assert await reception.quiet()


async def test_how_often_it_lets_one_through(reception: Reception) -> None:
    assert all([await reception.allows("thought", NOON) for _ in range(20)])
    for i in range(40):
        await remark(reception, NOON + i * HOUR / 6, answered=False)
    after = NOON + 7 * HOUR
    let_through = sum([await reception.allows("thought", after) for _ in range(200)])
    assert 15 <= let_through <= 60


async def test_it_can_start_over(reception: Reception) -> None:
    for i in range(12):
        await remark(reception, NOON + i * HOUR / 4, answered=False)
    await reception.count("hearing:wrong", NOON)
    await reception.forget()
    assert await reception.willing("thought", NOON) == 1
    learned = await reception.learned(NOON)
    assert learned.remarks == [] and learned.wrong == 0
