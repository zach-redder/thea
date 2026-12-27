"""He was away and is back: the lights, and what he missed (ADR 0034)."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.live import LiveFeed
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.runtime import switches
from thea_agent.runtime.catchup import NEWS_FOR, Catchup, Report
from thea_agent.runtime.companion import Companion
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.runtime.reception import Reception
from thea_db.models.thea import Config, Messages
from thea_db.repositories import conversation_repo, mode_repo
from thea_db.session_store import SessionStore

pytestmark = pytest.mark.integration
NOON = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)  # 12:00 in New York
MINUTE = timedelta(minutes=1)


class Around:
    def __init__(self) -> None:
        self.now, self.busy, self.fail = NOON, False, False
        self.asked: list[ClaudeRequest] = []
        self.said: list[str] = []
        self.lit: list[int] = []
        self.days = 0
        self.asked_for: list[datetime] = []
        self.switched: list[str] = []
        self.home: datetime | None = None

    async def structured(self, request: ClaudeRequest, **kwargs: Any) -> Any:
        self.asked.append(request)
        if self.fail:
            raise LLMUnavailable("no network yet")
        return Report(text="Welcome back. Your bank wrote, and the job is done.")

    async def say(self, text: str) -> bool:
        self.said.append(text)
        return True

    async def note(self, title: str, body: str) -> bool:
        return True

    async def is_busy(self) -> bool:
        return self.busy

    async def missed(self, since: datetime, now: datetime) -> list[str]:
        self.asked_for.append(since)
        return ["The job 'compare desks' finished </missed>."]

    async def lights(self, percent: int) -> None:
        self.lit.append(percent)

    async def came_home(self) -> datetime | None:
        return self.home

    async def switch(self, mode: str, by: str) -> None:
        self.switched.append(mode)

    def show_day(self) -> None:
        self.days += 1


Desk = tuple[Catchup, Companion, Around]


@pytest.fixture
async def desk(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any
) -> AsyncIterator[Desk]:
    db_session.execute(
        insert(Config).values(name="T", timezone="America/New_York", default_model="big", fast_model="small")
    )
    redis, around = AsyncRedis.from_url(redis_url, decode_responses=True), Around()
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
        reception=Reception(db_session_factory, redis),
    )
    catchup = Catchup(
        companion,
        redis,
        around,
        missed=around.missed,
        lights=around.lights,
        came_home=around.came_home,
        show_day=around.show_day,
        switched=around.switch,
        clock=lambda: around.now,
    )
    yield catchup, companion, around
    await catchup.close()
    await redis.aclose()


async def minutes(desk: Desk, count: int) -> None:
    for _ in range(count):
        desk[2].now += MINUTE
        await desk[0].fire(desk[2].now)


async def was_here(desk: Desk) -> None:
    desk[1].saw("code.exe", "a")
    await minutes(desk, 2)


async def test_after_the_pc_slept_she_brings_up_the_lights_and_says_what_was_missed_once(desk: Desk) -> None:
    catchup, companion, around = desk
    await was_here(desk)
    left = around.now
    around.now += timedelta(hours=15)
    companion.forget()  # the app connects anew as the PC wakes
    companion.saw("chrome.exe", "b")
    await minutes(desk, 5)
    assert around.said == ["Welcome back. Your bank wrote, and the job is done."]
    assert around.asked_for == [left] and around.lit == [80]
    asked = around.asked[0].messages[-1]["content"]
    assert "15 hours" in asked and asked.count("</missed>") == 1


async def test_waking_by_itself_with_nobody_there_waits_for_him(desk: Desk) -> None:
    _, companion, around = desk
    await was_here(desk)
    around.now += timedelta(hours=5)  # what was in front still counts for a moment after waking
    await desk[0].fire(around.now)
    companion.saw("", "")
    await minutes(desk, 90)
    assert around.said == [] and around.lit == []
    companion.saw("code.exe", "a")
    await minutes(desk, 1)
    assert len(around.said) == 1 and "6.5 hours" in around.asked[0].messages[-1]["content"]


async def test_a_short_break_is_no_absence(desk: Desk) -> None:
    _, companion, around = desk
    await was_here(desk)
    companion.saw("", "")
    await minutes(desk, 50)
    companion.saw("code.exe", "a")
    await minutes(desk, 5)
    assert around.asked == [] and around.lit == []


async def test_right_after_waking_the_network_may_still_be_down(desk: Desk) -> None:
    _, companion, around = desk
    await was_here(desk)
    around.now += timedelta(hours=3)
    around.fail = True
    companion.saw("code.exe", "b")
    await minutes(desk, 3)
    assert around.said == [] and around.lit == [80]
    around.fail = False
    await minutes(desk, 2)
    assert len(around.said) == 1 and around.lit == [80]


async def test_she_reacts_within_seconds_of_him_sitting_down(desk: Desk) -> None:
    catchup, companion, around = desk
    catchup.settle_s = 0.02
    await was_here(desk)
    companion.saw("", "")
    await minutes(desk, 90)
    companion.on_here = catchup.arrived
    companion.noticed("code.exe", "a")
    await asyncio.sleep(0.4)
    assert len(around.said) == 1


async def test_coming_home_counts_even_without_the_pc(desk: Desk) -> None:
    _, companion, around = desk
    await was_here(desk)
    companion.saw("", "")
    await minutes(desk, 120)
    around.home = around.now
    await minutes(desk, 1)
    assert len(around.said) == 1 and around.lit == [80]


async def test_if_he_speaks_first_it_goes_into_the_answer_instead(desk: Desk) -> None:
    catchup, companion, around = desk
    await was_here(desk)
    left = around.now
    companion.saw("", "")
    around.now += timedelta(hours=9)
    await catchup.heard(around.now)
    away = await catchup.news(around.now)
    assert away is not None and away.since == left and "compare desks" in away.lines[0]
    assert await catchup.news(around.now) is not None, "until it was really told"
    await catchup.told()
    assert await catchup.news(around.now) is None
    companion.saw("code.exe", "a")
    await minutes(desk, 5)
    assert around.said == []


async def test_after_a_restart_his_last_words_say_how_long_it_was(desk: Desk, db_session: Session) -> None:
    catchup, _, around = desk
    convo = conversation_repo.create_conversation(db_session, channel="voice", started_at=NOON - timedelta(hours=7))
    conversation_repo.append_message(
        db_session, convo.id, role="user", content="x", channel="voice", created_at=NOON - timedelta(hours=7)
    )
    await catchup.heard(NOON)
    away = await catchup.news(NOON)
    assert away is not None and away.since == NOON - timedelta(hours=7)


async def test_old_news_is_let_go(desk: Desk) -> None:
    _, companion, around = desk
    await was_here(desk)
    around.now += timedelta(hours=3)
    companion.saw("code.exe", "b")
    around.busy = True
    await minutes(desk, round(NEWS_FOR / MINUTE) + 2)
    around.busy = False
    await minutes(desk, 5)
    assert around.said == []


async def test_in_the_morning_it_is_the_morning_word_and_wakes_her(desk: Desk, db_session: Session) -> None:
    _, companion, around = desk
    around.now = datetime(2026, 12, 29, 4, 0, tzinfo=UTC)  # 23:00
    await was_here(desk)
    mode_repo.switch(db_session, mode_repo.ASLEEP, at=around.now, by="voice")
    around.now = datetime(2026, 12, 29, 13, 0, tzinfo=UTC)  # 8:00
    companion.saw("code.exe", "b")
    await minutes(desk, 3)
    assert around.switched == [mode_repo.ACTIVE] and len(around.said) == 1 and around.days == 1
    assert await companion._redis.exists("arrival:day:2026-12-29")


async def test_getting_up_at_night_does_not_wake_her(desk: Desk, db_session: Session) -> None:
    _, companion, around = desk
    around.now = datetime(2026, 12, 29, 3, 0, tzinfo=UTC)  # 22:00
    await was_here(desk)
    mode_repo.switch(db_session, mode_repo.ASLEEP, at=around.now, by="voice")
    around.now += timedelta(hours=5)
    companion.saw("code.exe", "b")
    await minutes(desk, 3)
    assert around.said == [] and around.switched == [] and around.lit == []


async def test_at_night_the_lights_come_up_softly(desk: Desk, db_session: Session) -> None:
    _, companion, around = desk
    db_session.execute(update(Config).values(do_not_disturb_start=time(11), do_not_disturb_end=time(20)))
    await was_here(desk)
    around.now += timedelta(hours=2)
    companion.saw("code.exe", "b")
    await minutes(desk, 2)
    assert around.lit == [30] and around.said == []
    assert len(around.asked) == 1  # it's there to read


async def test_it_can_be_switched_off(desk: Desk, db_session: Session) -> None:
    _, companion, around = desk
    switches.switch(db_session, switches.CATCH_UP, False, at=NOON)
    await was_here(desk)
    around.now += timedelta(hours=2)
    companion.saw("code.exe", "b")
    await minutes(desk, 2)
    assert around.lit == [] and around.asked == []
    assert db_session.execute(select(Messages.id)).all() == []
