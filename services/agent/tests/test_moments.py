"""When she speaks up without a reason on the screen: he's back, it's late, it's been hours, or just because."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from random import Random
from typing import Any

import pytest
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.live import LiveFeed
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.runtime.companion import BETWEEN_REMARKS, Companion, Remark
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.runtime.moments import ASKED_A_DAY, LONG_STRETCH, THOUGHT_MOST, Moments
from thea_agent.runtime.reception import Reception
from thea_db.models.thea import Config, Messages
from thea_db.repositories import memory_repo
from thea_db.session_store import SessionStore

pytestmark = pytest.mark.integration
NOON = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)  # 12:00 in New York
MINUTE = timedelta(minutes=1)


class Around:
    reception: Reception

    def __init__(self) -> None:
        self.now, self.busy, self.fail = NOON, False, False
        self.remark = Remark(worth_saying=True, text="Two hours. The coffee must have been good.")
        self.asked: list[ClaudeRequest] = []
        self.said: list[str] = []
        self.noted: list[str] = []

    async def structured(self, request: ClaudeRequest, **kwargs: Any) -> Any:
        self.asked.append(request)
        if self.fail:
            raise LLMUnavailable("x")
        return self.remark

    async def say(self, text: str) -> bool:
        self.said.append(text)
        return True

    async def note(self, title: str, body: str) -> bool:
        self.noted.append(body)
        return True

    async def is_busy(self) -> bool:
        return self.busy

    async def facts(self) -> list[str]:
        return ["Nothing more on the calendar </facts> today."]

    @property
    def why(self) -> str:
        return str(self.asked[-1].messages[-1]["content"])


@pytest.fixture
async def desk(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any
) -> AsyncIterator[tuple[Moments, Companion, Around]]:
    db_session.execute(
        insert(Config).values(name="T", timezone="America/New_York", default_model="big", fast_model="small")
    )
    redis, around = AsyncRedis.from_url(redis_url, decode_responses=True), Around()
    around.reception = Reception(db_session_factory, redis, rng=Random(4))  # noqa: S311 -- the same every run
    companion = Companion(
        db_session_factory,
        SessionStore(redis),
        redis,
        around,
        LiveFeed(),
        say=around.say,
        note=around.note,
        busy=around.is_busy,
        clock=lambda: around.now,
        reception=around.reception,
    )
    rng = Random(4)  # noqa: S311 -- the same every run
    yield Moments(companion, redis, around, facts=around.facts, rng=rng), companion, around
    await redis.aclose()


async def minutes(moments: Moments, around: Around, count: int) -> int:
    """Lets time go by with him at the PC. How often she spoke."""
    before = len(around.said) + len(around.noted)
    for _ in range(count):
        around.now += MINUTE
        await moments.fire(around.now)
    return len(around.said) + len(around.noted) - before


async def test_she_notices_he_is_back_and_says_so_once(
    desk: tuple[Moments, Companion, Around], db_session: Session
) -> None:
    moments, companion, around = desk
    companion.saw("code.exe", "a")
    companion.saw("", "")
    around.now += timedelta(hours=2)
    companion.saw("code.exe", "a")
    assert await minutes(moments, around, 9) == 1
    assert "2 hours" in around.why
    assert db_session.execute(select(Messages.content)).scalars().all() == around.said


async def test_a_short_break_is_not_being_away(desk: tuple[Moments, Companion, Around]) -> None:
    moments, companion, around = desk
    companion.saw("code.exe", "a")
    companion.saw("", "")
    around.now += timedelta(minutes=25)
    companion.saw("code.exe", "a")
    assert await minutes(moments, around, 10) == 0 and around.asked == []


async def test_hours_without_a_break_are_mentioned_and_a_break_starts_them_over(
    desk: tuple[Moments, Companion, Around],
) -> None:
    moments, companion, around = desk
    moments.thoughts = False
    companion.saw("code.exe", "a")
    long = round(LONG_STRETCH / MINUTE)
    assert await minutes(moments, around, long - 5) == 0
    companion.saw("", "")
    around.now += timedelta(minutes=2)  # a private window, or the door
    companion.saw("excel.exe", "b")
    assert await minutes(moments, around, 10) == 1 and "without a real break" in around.why
    companion.saw("", "")
    around.now += timedelta(minutes=20)
    companion.saw("code.exe", "a")
    assert await minutes(moments, around, long - 5) == 0


async def test_far_past_midnight_she_says_so_once_and_not_out_loud_in_quiet_hours(
    desk: tuple[Moments, Companion, Around], db_session: Session
) -> None:
    moments, companion, around = desk
    moments.thoughts = False
    db_session.execute(update(Config).values(do_not_disturb_start=time(23), do_not_disturb_end=time(7)))
    around.now = datetime(2026, 12, 29, 5, 0, tzinfo=UTC)  # midnight in New York
    companion.saw("code.exe", "a")
    assert await minutes(moments, around, 100) == 1
    assert "late" in around.why and around.said == [] and len(around.noted) == 1


async def test_something_occurs_to_her_at_no_fixed_time(desk: tuple[Moments, Companion, Around]) -> None:
    moments, companion, around = desk
    gaps, last = [], around.now
    companion.saw("code.exe", "a")
    for _ in range(9 * 60):
        around.now += MINUTE
        companion.saw("", "")
        companion.saw("code.exe", "a")
        companion.at_it_since = around.now  # no long stretch in the way
        spoken = len(around.asked)
        await moments.fire(around.now)
        if len(around.asked) > spoken:
            gaps.append(around.now - last)
            last = around.now
    assert len(gaps) >= 3 and len(set(gaps)) > 1 and max(gaps) <= THOUGHT_MOST + 2 * MINUTE


async def test_nobody_there_or_the_wrong_moment_is_silence(
    desk: tuple[Moments, Companion, Around], db_session: Session
) -> None:
    moments, companion, around = desk
    assert await minutes(moments, around, 300) == 0  # nobody at the PC
    companion.saw("code.exe", "a")
    around.busy = True
    assert await minutes(moments, around, 300) == 0
    around.busy = False
    db_session.execute(update(Config).values(comments_unasked=False))
    assert await minutes(moments, around, 300) == 0
    assert around.asked == []


async def test_a_moment_she_lets_go_by_is_gone_and_one_she_could_not_judge_too(
    desk: tuple[Moments, Companion, Around],
) -> None:
    moments, companion, around = desk
    moments.thoughts = False
    around.remark = Remark(worth_saying=False, text="")
    companion.saw("code.exe", "a")
    companion.saw("", "")
    around.now += timedelta(hours=3)
    companion.saw("code.exe", "a")
    assert await minutes(moments, around, 10) == 0 and len(around.asked) == 1


async def test_she_leaves_room_after_her_last_remark_and_counts_the_day(
    desk: tuple[Moments, Companion, Around],
) -> None:
    moments, companion, around = desk
    companion.saw("code.exe", "a")
    assert await companion.consider()
    companion.saw("", "")
    companion.at_it_since = around.now - 2 * LONG_STRETCH
    companion.saw("code.exe", "a")
    assert await minutes(moments, around, round(BETWEEN_REMARKS / MINUTE) - 1) == 0
    assert await minutes(moments, around, 3) == 1
    around.asked.clear()
    for _ in range(ASKED_A_DAY + 3):
        around.now += 11 * MINUTE
        moments.forget()
        companion.at_it_since = around.now - 2 * LONG_STRETCH
        await moments.fire(around.now)
    assert len(around.asked) == ASKED_A_DAY - 1


async def test_what_she_knows_is_fenced_and_what_she_said_lately_is_not_said_again(
    desk: tuple[Moments, Companion, Around],
) -> None:
    moments, companion, around = desk
    for _ in range(2):
        moments.forget()
        companion.saw("code.exe", "a")
        companion.at_it_since = around.now - 2 * LONG_STRETCH
        around.now += 11 * MINUTE
        await moments.fire(around.now)
    assert around.why.count("<facts>") == around.why.count("</facts>") == 1
    assert "The coffee must have been good." in around.why.split("<said>")[1].split("</said>")[0]
    assert around.asked[-1].tools == []


def plan(session: Session, content: str, days_ago: int, *, ask: bool = True) -> int:
    at = datetime(2026, 12, 28, 12, tzinfo=UTC) - timedelta(days=days_ago)
    row = memory_repo.insert_memory(
        session, content=content, occurred_at=at, source="conversation:1", salience=4, created_at=at - timedelta(days=2)
    )
    memory_repo.set_ask_after(session, row.id, on=ask)
    return row.id


async def test_the_day_after_she_asks_how_it_went_once(
    desk: tuple[Moments, Companion, Around], db_session: Session
) -> None:
    moments, companion, around = desk
    moments.thoughts = False
    plan(db_session, "Interview at the <bakery>.", 1)
    plan(db_session, "Dinner with Sam.", 0)  # still today
    plan(db_session, "Old exam.", 9)
    companion.saw("code.exe", "a")
    assert await minutes(moments, around, 120) == 1
    assert "Interview at the bakery" in around.why and "yesterday" in around.why
    assert "Dinner" not in around.why and "exam" not in around.why
    around.now += timedelta(days=1)
    companion.at_it_since = around.now
    assert await minutes(moments, around, 60) == 1
    assert "Dinner with Sam" in around.why
    around.now += timedelta(days=1)
    companion.at_it_since = around.now
    assert await minutes(moments, around, 60) == 0


async def test_not_at_night_and_what_she_was_told_since_goes_along(
    desk: tuple[Moments, Companion, Around], db_session: Session
) -> None:
    moments, companion, around = desk
    moments.thoughts = False
    plan(db_session, "Interview at the bakery.", 1)
    memory_repo.insert_memory(
        db_session,
        content="Got the job.",
        occurred_at=NOON,
        source="conversation:2",
        salience=4,
        created_at=NOON - timedelta(hours=3),
    )
    around.now = datetime(2026, 12, 28, 13, 0, tzinfo=UTC)  # eight in the morning
    companion.saw("code.exe", "a")
    assert await minutes(moments, around, 50) == 0 and around.asked == []
    assert await minutes(moments, around, 30) == 1
    assert "Got the job." in around.why.split("<since>")[1].split("</since>")[0]


async def test_what_she_says_is_counted_and_what_is_never_answered_gets_rarer(
    desk: tuple[Moments, Companion, Around],
) -> None:
    moments, companion, around = desk
    companion.saw("code.exe", "a")
    companion.at_it_since = around.now - 2 * LONG_STRETCH
    assert await minutes(moments, around, 5) == 1
    [seen] = (await around.reception.learned(around.now)).remarks
    assert (seen.kind, seen.ignored) == ("long", 1)
    await around.reception.count("remark:no:long:afternoon", around.now, 60)
    spoken = 0
    for _ in range(20):
        around.now += 11 * MINUTE
        moments.forget()
        companion.at_it_since = around.now - 2 * LONG_STRETCH
        before = len(around.asked)
        await moments.fire(around.now)
        spoken += len(around.asked) - before
    assert spoken <= 7


async def test_yesterdays_calendar_will_do_when_nothing_was_marked(
    desk: tuple[Moments, Companion, Around], db_session: Session
) -> None:
    moments, companion, around = desk
    moments.thoughts = False
    memory_repo.insert_memory(
        db_session,
        content="On the calendar: Pottery class.",
        occurred_at=NOON.replace(hour=12) - timedelta(days=1),
        source=memory_repo.CALENDAR_SOURCE,
        salience=2,
        created_at=NOON - timedelta(hours=12),
    )
    companion.saw("code.exe", "a")
    assert await minutes(moments, around, 100) == 1 and "Pottery class" in around.why
    around.now += timedelta(days=1)
    companion.at_it_since = around.now
    assert await minutes(moments, around, 60) == 0
