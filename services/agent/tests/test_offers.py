"""She sees what Zach is doing and offers the protocol that goes with it (ADR 0033)."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.live import LiveFeed
from thea_agent.runtime import switches
from thea_agent.runtime.companion import SPOKEN_A_DAY, Companion
from thea_agent.runtime.offers import GIVE_UP_AFTER, OPEN_FOR, Front, Offers, belongs
from thea_agent.runtime.protocols import BUILT_IN, Protocol, Protocols, Step
from thea_agent.runtime.reception import Reception
from thea_agent.tools.registry import ToolContext
from thea_db.models.thea import Config, Messages
from thea_db.repositories import mode_repo
from thea_db.session_store import SessionStore

pytestmark = pytest.mark.integration
NOON = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)
GAME = ("hades2.exe", "Hades II", True)
MOVIE = ("chrome.exe", "Dune - Netflix - Google Chrome", False)
OTHER = ("notepad.exe", "Notes", False)
BUILT = {p.name: p for p in BUILT_IN}


class Desk:
    def __init__(self) -> None:
        self.live, self.now = LiveFeed(), NOON
        self.busy = False
        self.said: list[str] = []
        self.ran: list[tuple[str, str]] = []

    async def say(self, text: str) -> bool:
        self.said.append(text)
        return True

    async def note(self, title: str, body: str) -> bool:
        return True

    async def is_busy(self) -> bool:
        return self.busy

    async def lights(self) -> list[str]:
        return []


Set = tuple[Offers, Protocols, Desk]


@pytest.fixture
async def desk(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any
) -> AsyncIterator[Set]:
    db_session.execute(insert(Config).values(name="T", timezone="America/New_York", default_model="b", fast_model="s"))
    redis, around = AsyncRedis.from_url(redis_url, decode_responses=True), Desk()
    protocols = Protocols(db_session_factory, redis, lights=around.lights)

    async def run(steps: list[Step], protocol: Protocol, ctx: ToolContext) -> list[str]:
        around.ran += [(protocol.name, s.tool) for s in steps]
        return []

    protocols._run = run  # type: ignore[method-assign]  # what a step does is test_protocols.py's
    companion = Companion(
        db_session_factory,
        SessionStore(redis),
        redis,
        None,  # type: ignore[arg-type]  # no model is ever asked
        around.live,
        say=around.say,
        note=around.note,
        busy=around.is_busy,
        reception=Reception(db_session_factory, redis),
        hushed=protocols.quiet,
        clock=lambda: around.now,
    )
    offers = Offers(companion, protocols, around.live, clock=lambda: around.now)
    protocols.offers = offers
    yield offers, protocols, around
    await offers.close()
    await redis.aclose()


def ctx(now: datetime = NOON) -> ToolContext:
    return ToolContext(session_id=0, now=now, timezone="UTC", location=None)


async def opens(offers: Offers, what: tuple[str, str, bool]) -> bool:
    """He's in it for long enough. True if she offered something."""
    offers.saw(*what)
    before = offers.open
    await offers.consider()
    return offers.open is not None and offers.open != before


async def says(protocols: Protocols, text: str) -> str | None:
    perform: Callable[[ToolContext], Awaitable[str]] | None = await protocols.wanted(text)
    return await perform(ctx()) if perform else None


@pytest.mark.parametrize(
    ("front", "name"),
    [
        (GAME, "game time"),
        (("javaw.exe", "Minecraft 1.21", False), "game time"),
        (("steamwebhelper.exe", "Steam", False), "game time"),
        (MOVIE, "movie night"),
        (("msedge.exe", "Prime Video: Dune", False), "movie night"),
        (("vlc.exe", "holiday.mkv - VLC media player", False), "movie night"),
        (("Code.exe", "main.py - thea", False), "focus"),
        (("chrome.exe", "Netflix stock falls again - News", False), None),
        (("chrome.exe", "The steam engine - Wikipedia", False), None),
        (OTHER, None),
        (("", "", False), None),
    ],
)
def test_what_goes_with_what(front: tuple[str, str, bool], name: str | None) -> None:
    assert [p.name for p in BUILT_IN if belongs(p, Front(*front))] == ([name] if name else [])


async def test_a_game_gets_the_offer_out_loud_and_with_buttons_and_yes_starts_it(
    desk: Set, db_session: Session
) -> None:
    offers, protocols, around = desk
    with around.live.watch() as screen:
        assert await opens(offers, GAME)
        event = screen.get_nowait()
    assert event is not None and event.model_dump()["offer"] == "game time"
    [said] = around.said
    assert "game time" in said.lower() and said.endswith("?")  # a question, so a bare "yeah" counts in the room
    assert "Hades" not in said  # titles are never kept, and this is
    assert db_session.scalars(select(Messages.content)).all() == [said]
    reply = await says(protocols, "yeah, go ahead")
    assert reply == "Game time." and (await protocols.active() or BUILT["focus"]).name == "game time"
    assert offers.open is None
    assert ("game time", "desktop_open") not in around.ran  # Steam doesn't come up over the game
    assert ("game time", "spotify_control") in around.ran


async def test_no_is_no_and_anything_else_drops_it(desk: Set) -> None:
    offers, protocols, around = desk
    assert await opens(offers, GAME)
    with around.live.watch() as screen:
        assert await says(protocols, "nah") is not None
        gone = screen.get_nowait()
    assert gone is not None and gone.model_dump() == {"type": "offer_over"}
    assert offers.open is None and await protocols.active() is None
    around.now += timedelta(minutes=2)  # not on top of what was just said
    assert await opens(offers, MOVIE)
    assert await says(protocols, "what's the weather") is None
    assert offers.open is None and await says(protocols, "yes") is None  # that yes is about something else


async def test_a_no_with_more_to_it_is_still_a_request(desk: Set) -> None:
    offers, protocols, _ = desk
    assert await opens(offers, GAME)
    assert await says(protocols, "no, play some music instead") is None
    assert offers.open is None


async def test_a_late_yes_is_not_an_answer(desk: Set) -> None:
    offers, protocols, around = desk
    assert await opens(offers, GAME)
    around.now += OPEN_FOR + timedelta(seconds=1)
    assert await says(protocols, "yes") is None


async def test_once_a_day_and_three_in_a_row_untaken_is_enough(desk: Set) -> None:
    offers, protocols, around = desk
    for _ in range(GIVE_UP_AFTER):
        assert await opens(offers, GAME)
        offers.drop()
        assert not await opens(offers, GAME)  # not twice the same day
        around.now += timedelta(days=1)
    assert not await opens(offers, GAME)
    await protocols.begin("game time", ctx())  # he does want it after all
    await protocols.end(ctx())
    around.now += timedelta(days=1)
    assert await opens(offers, GAME)


async def test_yes_keeps_it_coming(desk: Set) -> None:
    offers, protocols, around = desk
    for _ in range(GIVE_UP_AFTER + 1):
        assert await opens(offers, GAME)
        await says(protocols, "yes")
        await protocols.end(ctx())
        around.now += timedelta(days=1)


async def test_when_she_keeps_it_to_herself(desk: Set, db_session: Session) -> None:
    offers, protocols, around = desk
    around.busy = True
    assert not await opens(offers, GAME)
    around.busy = False
    for off, on in (
        ({"do_not_disturb": True}, {"do_not_disturb": False}),
        ({"privacy_mode": True}, {"privacy_mode": False}),
        ({"comments_unasked": False}, {"comments_unasked": True}),
    ):
        db_session.execute(update(Config).values(**off))
        assert not await opens(offers, GAME), off
        db_session.execute(update(Config).values(**on))
    mode_repo.switch(db_session, mode_repo.ASLEEP, at=NOON, by="test")
    assert not await opens(offers, GAME)
    mode_repo.switch(db_session, mode_repo.ACTIVE, at=NOON, by="test")
    switches.switch(db_session, switches.OFFERS, False, at=NOON)
    assert not await opens(offers, GAME)
    switches.switch(db_session, switches.OFFERS, True, at=NOON)
    await protocols.begin("focus", ctx())
    assert not await opens(offers, GAME)  # one at a time
    await protocols.end(ctx())
    assert await opens(offers, GAME)


async def test_it_is_spoken_even_when_her_remarks_are_used_up(desk: Set) -> None:
    offers, _, around = desk
    situation = await offers._companion.situation(NOON)
    assert situation is not None
    for _ in range(SPOKEN_A_DAY):
        await offers._companion.one_more("spoken", SPOKEN_A_DAY, situation.config, NOON)
    assert await opens(offers, GAME) and len(around.said) == 1


async def test_his_own_come_first(desk: Set, db_session: Session) -> None:
    offers, protocols, around = desk
    kept = {
        "raid night": Protocol(name="raid night", offer_for=["any game"]),
        "stream time": Protocol(
            name="stream time", start=[Step(tool="desktop_open", arguments={"kind": "app", "target": "OBS"})]
        ),
    }
    real = protocols.every

    async def every() -> list[Protocol]:
        return [*await real(), *kept.values()]

    protocols.every = every  # type: ignore[method-assign]
    assert await opens(offers, GAME) and offers.open == "raid night"
    offers.drop()
    around.now += timedelta(minutes=2)
    assert await opens(offers, ("obs64.exe", "OBS 30.2 - Profile: Untitled", False)) and offers.open == "stream time"


async def test_a_quiet_one_ends_by_itself_once_the_game_is_over(desk: Set, monkeypatch: pytest.MonkeyPatch) -> None:
    offers, protocols, around = desk
    offers.left_s = 0.02
    offers.noticed(*GAME)
    await protocols.begin("game time", ctx())
    offers.noticed("", "", False)  # only away from the keyboard
    await asyncio.sleep(0.1)
    assert await protocols.active() is not None
    offers.noticed(*OTHER)
    offers.noticed(*GAME)  # a quick look at something else
    await asyncio.sleep(0.1)
    assert await protocols.active() is not None
    offers.noticed(*OTHER)
    await asyncio.sleep(0.2)
    assert await protocols.active() is None


async def test_started_before_the_game_it_ends_with_it_too(desk: Set) -> None:
    offers, protocols, _ = desk
    offers.left_s = 0.02
    await protocols.begin("game time", ctx())
    offers.saw(*GAME)
    await offers.consider()
    offers.noticed(*OTHER)
    await asyncio.sleep(0.2)
    assert await protocols.active() is None


async def test_a_focus_session_isnt_ended_by_what_hes_in(desk: Set) -> None:
    offers, protocols, _ = desk
    offers.left_s, offers.held = 0.02, lambda: True
    await protocols.begin("game time", ctx())
    offers.saw(*GAME)
    await offers.consider()
    offers.noticed(*OTHER)
    await asyncio.sleep(0.2)
    assert await protocols.active() is not None


async def test_one_he_started_for_something_else_stays(desk: Set) -> None:
    offers, protocols, _ = desk
    offers.left_s = 0.01
    offers.noticed(*GAME)
    await protocols.begin("focus", ctx())
    offers.noticed(*OTHER)
    await asyncio.sleep(0.1)
    assert await protocols.active() is not None


async def test_it_comes_by_itself_after_a_moment_in_it(desk: Set) -> None:
    offers, _, around = desk
    offers.dwell_s = offers.retry_s = 0.01
    around.busy = True
    offers.noticed(*GAME)
    await asyncio.sleep(0.1)
    assert not around.said
    around.busy = False  # she waits for the right moment
    for _ in range(100):
        await asyncio.sleep(0.02)
        if around.said:
            break
    assert len(around.said) == 1
