"""She learns what he does at about the same time, and asks whether to do it (ADR 0034)."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.live import LiveFeed
from thea_agent.runtime import switches
from thea_agent.runtime.companion import Companion
from thea_agent.runtime.offers import OPEN_FOR, Offers
from thea_agent.runtime.protocols import Protocol, Protocols, Step
from thea_agent.runtime.reception import Reception
from thea_agent.runtime.routines import Routines, usual
from thea_agent.tools.registry import ToolContext
from thea_db.models.thea import Config
from thea_db.repositories import mode_repo, tool_repo
from thea_db.session_store import SessionStore

pytestmark = pytest.mark.integration
TODAY = datetime(2026, 12, 29, 5, 0, tzinfo=UTC)  # a Tuesday, midnight in New York
DAY, MINUTE = timedelta(days=1), timedelta(minutes=1)


def at(days_ago: int, hour: int, minute: int = 0) -> datetime:
    """That many days ago at this time in New York."""
    return TODAY - days_ago * DAY + timedelta(hours=hour, minutes=minute)


class Around:
    def __init__(self) -> None:
        self.live, self.now, self.busy = LiveFeed(), at(0, 22), False
        self.said: list[str] = []
        self.ran: list[Step] = []

    async def say(self, text: str) -> bool:
        self.said.append(text)
        return True

    async def note(self, title: str, body: str) -> bool:
        return True

    async def is_busy(self) -> bool:
        return self.busy


Set = tuple[Routines, Offers, Protocols, Around]


@pytest.fixture
async def desk(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any
) -> AsyncIterator[Set]:
    db_session.execute(insert(Config).values(name="T", timezone="America/New_York", default_model="b", fast_model="s"))
    redis, around = AsyncRedis.from_url(redis_url, decode_responses=True), Around()

    async def lights() -> list[str]:
        return []

    protocols = Protocols(db_session_factory, redis, lights=lights)

    async def ran(steps: list[Step], protocol: Protocol, ctx: ToolContext) -> list[str]:
        around.ran += steps
        return []

    protocols._run = ran  # type: ignore[method-assign]
    companion = Companion(
        db_session_factory,
        SessionStore(redis),
        redis,
        None,  # type: ignore[arg-type]  # no model has a say in this
        around.live,
        say=around.say,
        note=around.note,
        busy=around.is_busy,
        reception=Reception(db_session_factory, redis),
        hushed=protocols.quiet,
        clock=lambda: around.now,
    )
    offers = protocols.offers = Offers(companion, protocols, around.live, clock=lambda: around.now)
    routines = Routines(offers, protocols, companion)
    protocols.on_begun = routines.happened
    companion.saw("chrome.exe", "News")
    yield routines, offers, protocols, around
    await offers.close()
    await redis.aclose()


def ctx(now: datetime) -> ToolContext:
    return ToolContext(session_id=0, now=now, timezone="America/New_York", location=None)


def called(session: Session, when: datetime, tool: str, arguments: dict[str, Any], status: str = "done") -> None:
    tool_repo.log_call(
        session, conversation_id=None, tool_id=None, tool=tool, arguments=arguments, status=status, at=when
    )


async def asks(desk: Set, when: datetime) -> str | None:
    routines, _, _, around = desk
    around.now = when
    before = len(around.said)
    await routines.fire(when)
    await asyncio.sleep(0.05)
    return around.said[-1] if len(around.said) > before else None


@pytest.mark.parametrize(
    ("times", "found"),
    [
        ([(1, 22, 0), (2, 22, 20), (4, 21, 50)], True),
        ([(1, 22, 0), (2, 22, 20)], False),  # twice is a coincidence
        ([(1, 22, 0), (1, 22, 5), (1, 22, 10)], False),  # one evening
        ([(1, 22, 0), (2, 16, 0), (3, 9, 0), (4, 2, 0)], False),  # at any time
        ([(15, 22, 0), (16, 22, 0), (17, 22, 0)], False),  # long ago
    ],
)
def test_what_counts_as_a_routine(times: list[tuple[int, int, int]], found: bool) -> None:
    assert (usual([at(*t) for t in times], at(0, 22), "America/New_York") is not None) == found


def test_around_midnight_it_is_still_the_same_evening() -> None:
    times = [at(1, 0, 10), at(1, 23, 50), at(3, 0, 5)]
    assert usual(times, at(0, 23, 55), "America/New_York") is not None


def test_what_he_does_on_weekdays_is_not_asked_at_the_weekend() -> None:
    weekdays = [at(d, 9) for d in (1, 4, 5)]  # Monday, Friday, Thursday
    assert usual(weekdays, at(0, 9), "America/New_York") is not None
    assert usual(weekdays, at(-4, 9), "America/New_York") is None  # Saturday


async def test_she_asks_about_what_he_usually_starts_now_and_a_yes_starts_it(desk: Set) -> None:
    routines, _, protocols, around = desk
    for days in (1, 2, 3):
        around.now = at(days, 22, days)
        await protocols.begin("wind down", ctx(around.now))
        await protocols.end(ctx(around.now))
    assert await asks(desk, at(0, 18)) is None
    said = await asks(desk, at(0, 22))
    assert said is not None and "wind" in said.lower()
    perform = await protocols.wanted("yeah")
    assert perform is not None
    await perform(ctx(around.now))
    active = await protocols.active()
    assert active is not None and active.name == "wind down"


async def test_once_a_day_and_not_when_it_is_done_already(desk: Set) -> None:
    routines, offers, protocols, around = desk
    for days in (1, 2, 3):
        await routines.happened("wind down", at(days, 22))
    await routines.happened("wind down", at(0, 21, 40))
    assert await asks(desk, at(0, 22)) is None
    assert await asks(desk, at(-1, 22)) is not None
    around.now += OPEN_FOR + MINUTE
    assert await asks(desk, at(-1, 22, 5)) is None


async def test_music_at_the_same_time_is_a_routine_too(desk: Set, db_session: Session) -> None:
    _, _, protocols, around = desk
    for days in (1, 2, 3):
        called(db_session, at(days, 22), "spotify_play", {"query": "lofi beats", "kind": "playlist"})
        called(db_session, at(days, 22), "home_unlock", {"device": "door"})
        called(db_session, at(days, 22), "desktop_command", {"command": "x"})
    said = await asks(desk, at(0, 22))
    assert said is not None and "lofi beats" in said
    perform = await protocols.wanted("yes please")
    assert perform is not None and "Done" in await perform(ctx(around.now))
    assert [(s.tool, s.arguments["query"]) for s in around.ran] == [("spotify_play", "lofi beats")]


async def test_what_failed_or_a_protocol_did_is_not_his_habit(desk: Set, db_session: Session) -> None:
    for days in (1, 2, 3):
        called(db_session, at(days, 22), "spotify_play", {"query": "x"}, status="failed")
        called(db_session, at(days, 22), "spotify_play", {"query": "calm evening", "kind": "playlist"})
        await desk[0].happened("wind down", at(days, 22))
    said = await asks(desk, at(0, 22))
    assert said is not None and "calm evening" not in said


async def test_before_his_usual_bedtime_she_offers_to_wind_down(desk: Set, db_session: Session) -> None:
    for days in (3, 2, 1):
        mode_repo.switch(db_session, mode_repo.ASLEEP, at=at(days, 23), by="voice")
        mode_repo.switch(db_session, mode_repo.ACTIVE, at=at(days - 1, 8), by="voice")
    assert await asks(desk, at(0, 20)) is None
    said = await asks(desk, at(0, 22, 20))
    assert said is not None and "wind" in said.lower()


async def test_three_noes_and_she_stops(desk: Set) -> None:
    routines, offers, _, around = desk
    asked = 0
    for days in range(1, 9):
        await routines.happened("wind down", at(days, 22))
    for later in range(6):
        await routines.happened("focus", at(-later, 3))
        asked += await asks(desk, at(-later, 22)) is not None
        around.now += OPEN_FOR + MINUTE
        assert offers.open is None
    assert asked == 3


async def test_it_can_be_switched_off_and_waits_for_him(desk: Set, db_session: Session) -> None:
    routines, offers, _, around = desk
    for days in (1, 2, 3):
        await routines.happened("wind down", at(days, 22))
    switches.switch(db_session, switches.ROUTINES, False, at=TODAY)
    assert await asks(desk, at(0, 22)) is None
    switches.switch(db_session, switches.ROUTINES, True, at=TODAY)
    around.busy = True
    assert await asks(desk, at(0, 22, 1)) is None
    around.busy = False
    offers._companion.saw("", "")
    assert await asks(desk, at(0, 22, 2)) is None
    offers._companion.saw("chrome.exe", "News")
    assert await asks(desk, at(0, 22, 3)) is not None
