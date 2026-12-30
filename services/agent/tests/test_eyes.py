"""Seeing him through the camera in his room: when a picture is taken, what's kept, and when she says something."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.eyes import EyesUnavailable
from thea_agent.channels.live import LiveEyes, LiveFeed
from thea_agent.runtime.companion import Companion
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.runtime.eyes import BETWEEN_LOOKS, LENT_FOR, LOOKS_A_DAY, Eyes, Sight, eyes_tools
from thea_agent.runtime.reception import Reception
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolOutput
from thea_contracts import EyesStatus, Still, VisionEvent
from thea_db.models.thea import Config, Messages
from thea_db.repositories import mode_repo
from thea_db.session_store import SessionStore

pytestmark = pytest.mark.integration
NOON = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)  # 12:00 in New York
MINUTE = timedelta(minutes=1)


class Room:
    def __init__(self) -> None:
        self.now, self.busy, self.gone, self.due = NOON, False, False, False
        self.told: list[bool] = []
        self.still: Still | None = Still(image="cGljdHVyZQ==", holding=["backpack"])
        self.taken = 0
        self.company = self.present = False
        self.sight = Sight(alone=True, doing="on the way out", wearing="grey hoodie", carrying="gym bag", mood="lively")
        self.asked: list[ClaudeRequest] = []
        self.models: list[str] = []
        self.said: list[str] = []
        self.here = 0

    async def watch(self, on: bool) -> EyesStatus:
        if self.gone:
            raise EyesUnavailable("The camera service isn't running.")
        self.told.append(on)
        return EyesStatus(watching=on, present=on and self.present, company=on and self.company)

    async def look(self) -> Still | None:
        self.taken += 1
        return self.still

    async def structured(self, request: ClaudeRequest, **kwargs: Any) -> Any:
        self.asked.append(request)
        self.models.append(kwargs["model"])
        return self.sight

    async def say(self, text: str) -> bool:
        self.said.append(text)
        return True

    async def note(self, title: str, body: str) -> bool:
        return True

    async def is_busy(self) -> bool:
        return self.busy

    async def is_due(self, now: datetime) -> bool:
        return self.due

    def on_here(self) -> None:
        self.here += 1


Seeing = tuple[Eyes, Room, Companion]


@pytest.fixture
async def seeing(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any
) -> AsyncIterator[Seeing]:
    db_session.execute(
        insert(Config).values(name="T", timezone="America/New_York", default_model="big", fast_model="small")
    )
    redis, room = AsyncRedis.from_url(redis_url, decode_responses=True), Room()
    companion = Companion(
        db_session_factory,
        SessionStore(redis),
        redis,
        room,
        LiveFeed(),
        say=room.say,
        note=room.note,
        busy=room.is_busy,
        clock=lambda: room.now,
        reception=Reception(db_session_factory, redis),
    )
    companion.on_here = room.on_here
    eyes = Eyes(companion, redis, room, room, companion.live, due=room.is_due, clock=lambda: room.now)
    eyes.settle_s = eyes.again_s = 0.0
    await eyes.switch(True)
    yield eyes, room, companion
    await eyes.close()
    await redis.aclose()


async def saw(eyes: Eyes, label: Any, *holding: str) -> None:
    eyes.saw(VisionEvent(label=label, holding=list(holding)))
    await eyes.settled()


def messages(session: Session) -> list[str]:
    return [str(m) for m in session.scalars(select(Messages.content))]


async def test_off_until_he_switches_it_on(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    await eyes.switch(False)
    room.told.clear()
    await eyes.refresh()
    assert room.told == [], "it was told to close them once, and nothing has asked for more"
    await saw(eyes, "came")
    assert room.taken == 0 and await eyes.seen(room.now) == ()


async def test_he_comes_in_and_she_remembers_it_in_words(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    await saw(eyes, "came", "backpack")
    assert room.taken == 1 and room.models == ["small"] and eyes.present
    seen = await eyes.seen(room.now)
    assert len(seen) == 1 and "gym bag" in seen[0] and "grey hoodie" in seen[0]
    assert room.said == [], "nothing worth saying"
    kept = [str(await eyes.redis.get(k) or "") for k in await eyes.redis.keys("eyes:*") if "note" not in k]
    assert not any("cGljdHVyZQ" in k for k in kept)


async def test_the_picture_goes_along_once_and_nothing_names_him(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    await saw(eyes, "changed")
    content = room.asked[0].messages[0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["data"] == "cGljdHVyZQ=="
    assert "backpack" in content[1]["text"]


async def test_what_matters_is_looked_at_twice_and_said(seeing: Seeing, db_session: Session) -> None:
    eyes, room, _ = seeing
    room.sight = room.sight.model_copy(update={"matters": "helpful", "text": "It's sleeting. Take the other shoes."})
    await saw(eyes, "holding", "backpack")
    assert room.models == ["small", "big"] and room.said == ["It's sleeting. Take the other shoes."]
    assert messages(db_session) == room.said


async def test_someone_else_there_means_no_picture_and_no_remark(seeing: Seeing) -> None:
    eyes, room, companion = seeing
    await saw(eyes, "company")
    await saw(eyes, "changed")
    assert eyes.company and room.taken == 0
    assert await companion.situation(room.now) is None
    await saw(eyes, "alone")
    assert not eyes.company and await companion.situation(room.now) is not None


async def test_company_walking_in_while_she_thinks_silences_her(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    room.sight = room.sight.model_copy(update={"matters": "helpful", "text": "Your doctor's at three."})

    async def slow(request: ClaudeRequest, **kwargs: Any) -> Any:
        eyes.saw(VisionEvent(label="company"))
        return room.sight

    room.structured = slow  # type: ignore[method-assign]
    await saw(eyes, "came")
    assert room.said == [] and await eyes.seen(room.now) == ()


async def test_if_claude_sees_a_second_person_nothing_is_kept(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    room.sight = room.sight.model_copy(update={"alone": False, "matters": "aside", "text": "Hi, you two."})
    await saw(eyes, "came")
    assert await eyes.seen(room.now) == () and room.said == []


async def test_no_picture_without_one_person_to_look_at(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    room.still = None
    await saw(eyes, "came")
    assert room.asked == [] and room.taken > 1, "tried again, then let go"
    assert room.here == 1, "he's here all the same"


@pytest.mark.parametrize("mode", [mode_repo.PRIVATE, mode_repo.ASLEEP, mode_repo.OFF])
async def test_her_eyes_are_closed_unless_shes_active(
    seeing: Seeing, db_session_factory: sessionmaker[Session], mode: str
) -> None:
    eyes, room, _ = seeing
    with db_session_factory() as session:
        mode_repo.switch(session, mode, at=room.now, by="test")
        session.commit()
    await eyes.refresh()
    assert room.told[-1] is False
    await saw(eyes, "came")
    assert room.taken == 0


async def test_quiet_hours_and_a_days_limit(seeing: Seeing, db_session: Session) -> None:
    eyes, room, _ = seeing
    for _ in range(LOOKS_A_DAY + 3):
        room.now += BETWEEN_LOOKS
        await saw(eyes, "changed")
    assert len(room.asked) == LOOKS_A_DAY
    room.asked.clear()
    room.now += timedelta(days=1)
    local = room.now.replace(tzinfo=None) - timedelta(hours=5)
    db_session.execute(
        update(Config).values(
            do_not_disturb_start=(local - timedelta(hours=1)).time(),
            do_not_disturb_end=(local + timedelta(hours=1)).time(),
        )
    )
    await saw(eyes, "changed")
    assert room.asked == []


async def test_looks_keep_a_distance(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    await saw(eyes, "came")
    room.now += timedelta(seconds=20)
    eyes.saw(VisionEvent(label="holding", holding=["backpack"]))
    await asyncio.sleep(0.05)
    assert room.taken == 1, "waits for its turn"


async def test_hands_get_the_camera_and_give_it_back(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    await eyes.lend(True)
    assert room.told[-1] is False
    await eyes.lend(False)
    assert room.told[-1] is True
    await eyes.lend(True)
    room.now += LENT_FOR + MINUTE  # the window was closed without a word
    await eyes.refresh()
    assert room.told[-1] is True


async def test_company_isnt_forgotten_while_hands_have_the_camera(seeing: Seeing) -> None:
    eyes, _, _ = seeing
    await saw(eyes, "company")
    await eyes.lend(True)
    assert eyes.company


async def test_after_an_absence_the_catch_up_speaks_and_she_only_notes(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    room.due = True
    room.sight = room.sight.model_copy(update={"matters": "aside", "text": "Good run?"})
    await saw(eyes, "came")
    assert room.said == [] and room.here == 1 and len(await eyes.seen(room.now)) == 1


async def test_coming_into_view_counts_as_being_here(seeing: Seeing) -> None:
    eyes, _, companion = seeing
    assert not companion.in_view
    await saw(eyes, "came")
    assert companion.in_view
    await saw(eyes, "left")
    assert not companion.in_view


async def test_notes_fade_and_can_be_forgotten(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    await saw(eyes, "came")
    assert await eyes.seen(room.now + timedelta(hours=6)) == ()
    await eyes.forget()
    assert await eyes.seen(room.now) == () and await eyes.notes() == []


async def test_without_the_service_shes_simply_blind(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    room.gone = True
    await eyes.refresh()
    assert not eyes.watching and eyes.problem == "The camera service isn't running."


async def test_screens_hear_when_her_eyes_open_and_close(seeing: Seeing) -> None:
    eyes, _, companion = seeing
    with companion.live.watch() as events:
        await eyes.switch(False)
        event = events.get_nowait()
        assert isinstance(event, LiveEyes) and not event.watching


@pytest.mark.parametrize(
    ("said", "on"),
    [("Close your eyes, please", False), ("turn the camera off", False), ("THEA, open your eyes", True)],
)
async def test_her_eyes_by_voice(seeing: Seeing, said: str, on: bool) -> None:
    eyes, _, _ = seeing
    await eyes.switch(not on)
    reflex = eyes.reflex(said)
    assert reflex is not None and reflex.perform is not None
    assert await reflex.perform(ToolContext(1, NOON, None, None))
    assert eyes.on is on


@pytest.mark.parametrize("said", ["he should close his eyes", "close your eyes and imagine a beach", "camera prices"])
async def test_other_words_leave_them_alone(seeing: Seeing, said: str) -> None:
    assert seeing[0].reflex(said) is None


async def test_how_do_i_look(seeing: Seeing) -> None:
    eyes, room, _ = seeing
    look = next(t for t in eyes_tools(eyes) if t.name == "look_at_them")
    ctx = ToolContext(1, NOON, None, None)
    found = await look.handler({}, ctx)
    assert isinstance(found, ToolOutput) and found.image == "cGljdHVyZQ=="
    await saw(eyes, "company")
    with pytest.raises(ToolFailure):
        await look.handler({}, ctx)
    await eyes.switch(False)
    with pytest.raises(ToolFailure, match="off"):
        await look.handler({}, ctx)
