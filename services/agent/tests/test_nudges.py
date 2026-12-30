"""What she brings up by herself: time to leave, something starting soon, no run in days."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.push import Note
from thea_agent.integrations.directions import Trip
from thea_agent.integrations.google_calendar import Event
from thea_agent.scheduler.nudges import SPOKEN_A_DAY, Nudges
from thea_agent.tools.registry import ToolFailure
from thea_db.models.environment import Locations
from thea_db.models.thea import Config
from thea_db.phone_store import PhoneStore
from thea_db.repositories import metric_repo, mode_repo

pytestmark = pytest.mark.integration
TZ = ZoneInfo("America/New_York")
NOON = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)  # 12:00 in New York
OFFICE = "Smile Dental, 5 Oak St, Springfield"


def event(title: str, start: datetime, **kwargs: Any) -> Event:
    found: dict[str, Any] = {"location": None, "declined": False, "free": False, **kwargs}
    return Event(title=title, start=start, end=start + timedelta(hours=1), **found)


class World:
    def __init__(self) -> None:
        self.events: list[Event] = []
        self.trip: Trip | None = Trip(seconds=22 * 60, traffic_seconds=8 * 60)
        self.asked: list[tuple[str, str]] = []
        self.notes: list[Note] = []
        self.said: list[str] = []
        self.devices = 1
        self.busy = False

    async def calendar(self, begin: datetime, end: datetime) -> list[Event]:
        return [e for e in self.events if isinstance(e.start, datetime) and begin - timedelta(hours=1) < e.start < end]

    async def travel(self, origin: str, destination: str) -> Trip:
        self.asked.append((origin, destination))
        if self.trip is None:
            raise ToolFailure("no route")
        return self.trip

    async def notify(self, note: Note, *, ttl_s: int) -> int:
        self.notes.append(note)
        return self.devices

    async def say(self, text: str) -> bool:
        self.said.append(text)
        return True

    async def is_busy(self) -> bool:
        return self.busy


@pytest.fixture
async def made(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any
) -> AsyncIterator[tuple[Nudges, World, AsyncRedis]]:
    db_session.execute(insert(Config).values(name="T", timezone="America/New_York", units="imperial"))
    db_session.execute(insert(Locations).values(name="Home", address="1 Elm St", city="Springfield"))
    redis, world = AsyncRedis.from_url(redis_url, decode_responses=True), World()
    nudges = Nudges(
        db_session_factory,
        redis,
        world,
        PhoneStore(redis),
        calendar=world.calendar,
        travel=world.travel,
        say=world.say,
        busy=world.is_busy,
    )
    yield nudges, world, redis
    await redis.aclose()


Made = tuple[Nudges, World, AsyncRedis]


async def test_something_starting_soon_is_said_once(made: Made) -> None:
    nudges, world, _ = made
    world.events = [event("Standup", NOON)]
    await nudges.fire(NOON - timedelta(minutes=11))
    assert world.notes == []
    for minute in (10, 9, 8):
        await nudges.fire(NOON - timedelta(minutes=minute))
    [note] = world.notes
    assert note.title == "Standup in 10 min" and "12:00 PM" in note.body
    [said] = world.said
    assert "Standup" not in said, "anybody could be in the room, and somebody else may have written the title"


async def test_what_he_wont_be_at_is_left_alone(made: Made) -> None:
    nudges, world, _ = made
    allday = Event("Holiday", date(2026, 12, 28), date(2026, 12, 29), None, False, False)
    world.events = [event("No", NOON, declined=True), event("Maybe", NOON, free=True), allday]
    await nudges.fire(NOON - timedelta(minutes=9))
    assert world.notes == []


async def test_she_says_when_to_leave_with_the_traffic_in_it(made: Made) -> None:
    nudges, world, _ = made
    world.events = [event("Dentist", NOON, location=OFFICE)]
    await nudges.fire(NOON - timedelta(minutes=60))
    assert world.notes == [] and world.asked == [("1 Elm St, Springfield", OFFICE)]
    for minute in range(40, 0, -1):  # 22 min away and 5 to spare: leave at 11:33, told ten minutes before
        await nudges.fire(NOON - timedelta(minutes=minute))
    [note] = world.notes
    assert note.title == "Leave by 11:33 AM"
    assert "Dentist" in note.body and "22 min" in note.body and "8 min" in note.body
    assert len(world.said) == 1 and "Dentist" not in world.said[0]
    assert len(world.asked) <= 6, "each look at the traffic counts against a quota"


async def test_worse_traffic_moves_it_forward(made: Made) -> None:
    nudges, world, _ = made
    world.events = [event("Dentist", NOON, location=OFFICE)]
    await nudges.fire(NOON - timedelta(minutes=70))
    world.trip = Trip(seconds=50 * 60, traffic_seconds=36 * 60)
    for minute in range(69, 49, -1):
        await nudges.fire(NOON - timedelta(minutes=minute))
    [note] = world.notes
    assert note.title == "Leave by 11:05 AM"


async def test_without_a_route_it_is_an_ordinary_heads_up(made: Made) -> None:
    nudges, world, redis = made
    world.events = [
        event("Call", NOON, location="https://meet.example/abc, room 2"),
        event("Desk", NOON, location="Room 4"),
    ]
    await nudges.fire(NOON - timedelta(minutes=9))
    assert world.asked == [] and len(world.notes) == 2
    world.notes.clear()
    world.trip = None
    world.events = [event("Dentist", NOON, location=OFFICE)]
    nudges.look_again()
    for minute in (9, 8, 7):
        await nudges.fire(NOON - timedelta(minutes=minute))
    assert len(world.asked) == 1 and [n.title for n in world.notes] == ["Dentist in 9 min"]


async def test_away_from_home_she_doesnt_guess_the_trip(made: Made) -> None:
    nudges, world, redis = made
    world.events = [event("Dentist", NOON, location=OFFICE)]
    await PhoneStore(redis).update({"place": "Work"}, at=NOON - timedelta(hours=1))
    await nudges.fire(NOON - timedelta(minutes=35))
    assert world.asked == [] and world.notes == []


async def test_a_phone_that_cant_be_reached_is_tried_again(made: Made) -> None:
    nudges, world, _ = made
    world.busy, world.devices = True, 0
    world.events = [event("Standup", NOON)]
    await nudges.fire(NOON - timedelta(minutes=9))
    world.devices = 1
    await nudges.fire(NOON - timedelta(minutes=8))
    await nudges.fire(NOON - timedelta(minutes=7))
    assert len(world.notes) == 2 and world.said == []


@pytest.mark.parametrize("off", [{"comments_unasked": False}, {"do_not_disturb": True}])
async def test_the_switches_keep_her_quiet(made: Made, db_session: Session, off: dict[str, bool]) -> None:
    nudges, world, _ = made
    db_session.execute(update(Config).values(**off))
    world.events = [event("Standup", NOON)]
    await nudges.fire(NOON - timedelta(minutes=9))
    assert world.notes == []


async def test_asleep_she_says_nothing_and_at_night_only_the_phone_does(made: Made, db_session: Session) -> None:
    nudges, world, _ = made
    world.events = [event("Early", NOON)]
    db_session.execute(update(Config).values(do_not_disturb_start=time(11), do_not_disturb_end=time(13)))
    await nudges.fire(NOON - timedelta(minutes=9))
    assert len(world.notes) == 1 and world.said == []
    mode_repo.switch(db_session, mode_repo.ASLEEP, at=NOON, by="t")
    world.events = [event("Other", NOON)]
    nudges.look_again()
    await nudges.fire(NOON - timedelta(minutes=8))
    assert len(world.notes) == 1


async def test_the_voice_is_used_sparingly(made: Made) -> None:
    nudges, world, _ = made
    world.events = [event(f"Meeting {i}", NOON + timedelta(minutes=i)) for i in range(SPOKEN_A_DAY + 3)]
    await nudges.fire(NOON - timedelta(minutes=1))
    assert len(world.said) == SPOKEN_A_DAY and len(world.notes) == SPOKEN_A_DAY + 3


FIVE = datetime(2026, 12, 28, 22, 0, tzinfo=UTC)  # 17:00 in New York
TODAY = date(2026, 12, 28)


def ran(session: Session, *days_ago: int, worn: int = 0) -> None:
    def put(name: str, area: str, ago: int, value: float) -> None:
        day = TODAY - timedelta(days=ago)
        metric_repo.put(session, area=area, name=name, day=day, tz=TZ, value=value, unit=None, source="garmin")

    for ago in days_ago:
        put("running_miles", "activity", ago, 3.1)
    put("resting_heart_rate", "body", worn, 55)


async def test_days_without_a_run_come_up_in_the_afternoon(made: Made, db_session: Session) -> None:
    nudges, world, _ = made
    ran(db_session, 4, 6, 8, 10)
    await nudges.fire(FIVE - timedelta(minutes=1))
    assert world.notes == []
    await nudges.fire(FIVE)
    await nudges.fire(FIVE + timedelta(minutes=1))
    [note] = world.notes
    assert "4 days" in note.body and world.said == []
    await nudges.fire(FIVE + timedelta(days=1))
    assert len(world.notes) == 1, "once is a nudge, daily is nagging"


@pytest.mark.parametrize(
    "days",
    [(), (4,), (3, 5, 7), (5, 12, 19, 26), (40, 42, 44)],
    ids=["never ran", "not a habit", "only three days", "weekly runner", "stopped long ago"],
)
async def test_no_nudge_when_it_would_be_wrong(made: Made, db_session: Session, days: tuple[int, ...]) -> None:
    nudges, world, _ = made
    ran(db_session, *days)
    await nudges.fire(FIVE)
    assert world.notes == []


async def test_a_watch_that_hasnt_synced_proves_nothing(made: Made, db_session: Session) -> None:
    nudges, world, _ = made
    ran(db_session, 4, 6, 8, worn=3)
    await nudges.fire(FIVE)
    assert world.notes == []
