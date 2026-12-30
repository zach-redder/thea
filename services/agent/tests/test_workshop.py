"""The workshop: everything she has on something, spread out on the screen (docs/desktop.md#the-workshop)."""

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import BaseModel
from sqlalchemy import insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.focus.tasks import Task
from thea_agent.integrations.github import PullRequest
from thea_agent.integrations.google_calendar import Event
from thea_agent.runtime.jobs import Job
from thea_agent.runtime.workshop import Sources, Workshop, WorkshopView, workshop_tool
from thea_agent.stats.numbers import StatsBook
from thea_agent.tools.registry import ToolContext, ToolFailure
from thea_db.models.identity import Goals, Projects, Relationships
from thea_db.repositories import metric_repo

NOW = datetime(2026, 12, 25, 18, 0, tzinfo=UTC)


class Fakes:
    """Accounts and the PC, pretended."""

    def __init__(self) -> None:
        self.memories = ["The kite needs a longer tail."]
        self.asked: list[str] = []
        self.files = [r"D:\code\kite", r"D:\code\kite\Downloads\bad.pdf"]
        self.broken = False
        self.slow = asyncio.Event()
        self.slow.set()
        self.opened: list[str] = []

    async def recall(self, text: str, now: datetime) -> Sequence[tuple[str, datetime | None]]:
        self.asked.append(text)
        return [(m, NOW - timedelta(days=2)) for m in self.memories]

    async def events(self, begin: datetime, end: datetime, query: str | None) -> list[Event]:
        if self.broken:
            raise ToolFailure("Google isn't connected.")
        hour = NOW + timedelta(hours=3)
        return [Event("Kite test flight", hour, hour + timedelta(hours=1), None, False, False)]

    async def prs(self) -> list[PullRequest]:
        return [
            PullRequest("someone/kite", 4, "Add a tail", None, False, "SUCCESS", None, NOW),
            PullRequest("someone/other", 5, "Unrelated", None, False, None, None, NOW),
        ]

    async def find(self, words: Sequence[str], now: datetime) -> list[str]:
        await self.slow.wait()
        return self.files

    async def open(self, target: str, now: datetime) -> bool:
        self.opened.append(target)
        return True

    async def reminders(self) -> list[tuple[str, datetime]]:
        return [("Buy string for the kite", NOW), ("Call the dentist", NOW)]

    async def tasks(self) -> list[Task]:
        def task(number: int, title: str, project: str | None) -> Task:
            return Task(number, title, None, project, None, None, False, None, "open", False, False, "zach", None)

        return [task(1, "Sew the tail", "Kite"), task(2, "Buy milk", None)]

    def jobs(self) -> list[Job]:
        return [Job(title="Compare kite fabrics", task="x", session_id=1, careful=False, started_at=NOW)]


def make(factory: sessionmaker[Session]) -> tuple[Workshop, Fakes, list[WorkshopView]]:
    fakes, shown = Fakes(), list[WorkshopView]()

    def show(view: BaseModel) -> bool:
        assert isinstance(view, WorkshopView)
        shown.append(view)
        return True

    sources = Sources(
        recall=fakes.recall,
        events=fakes.events,
        prs=fakes.prs,
        find=fakes.find,
        open=fakes.open,
        reminders=fakes.reminders,
        tasks=fakes.tasks,
        jobs=fakes.jobs,
        stats=StatsBook(factory),
    )
    return Workshop(factory, sources, show), fakes, shown


@pytest.fixture
def filled(db_session: Session) -> Session:
    db_session.execute(insert(Projects).values(project_name="Kite", status="active", notes="Red, two metres."))
    db_session.execute(insert(Goals).values(goal="Fly the kite by May", type="fun"))
    db_session.execute(insert(Relationships).values(name="Robin Vale", relationship_type="friend"))
    return db_session


def titles(views: list[WorkshopView]) -> dict[str, list[str]]:
    return {p.id: [r.label for r in p.rows] for v in views for p in v.panels}


async def test_a_project_brings_everything_about_it(filled: Session, db_session_factory: sessionmaker[Session]) -> None:
    workshop, _, shown = make(db_session_factory)
    first = await workshop.open("my kite project", NOW)
    await workshop.settled()
    assert (first.title, first.topic, first.more) == ("Kite", "projects:Kite", False)
    found = titles(shown)
    assert "Status" in found["overview"]
    assert found["memories"] == ["The kite needs a longer tail."]
    assert found["calendar"] == ["Kite test flight"]
    assert found["github"] == ["Add a tail"]
    assert found["reminders"] == ["Buy string for the kite"]
    assert found["tasks"] == ["Sew the tail"]
    assert found["jobs"] == ["Compare kite fabrics"]
    assert found["related"] == ["Fly the kite by May"]
    assert found["files"] == ["kite"]  # nothing out of a downloads folder


async def test_what_is_at_hand_comes_first_and_the_rest_follows(
    filled: Session, db_session_factory: sessionmaker[Session]
) -> None:
    workshop, fakes, shown = make(db_session_factory)
    fakes.slow.clear()
    await workshop.open("Kite", NOW)
    assert "overview" in titles(shown) and "files" not in titles(shown)
    fakes.slow.set()
    await workshop.settled()
    assert "files" in titles(shown) and all(v.more for v in shown[1:])


async def test_opening_another_drops_what_was_still_coming(
    filled: Session, db_session_factory: sessionmaker[Session]
) -> None:
    workshop, fakes, shown = make(db_session_factory)
    fakes.slow.clear()
    await workshop.open("Kite", NOW)
    await workshop.open("Robin", NOW)
    fakes.slow.set()
    await workshop.settled()
    assert [v.title for v in shown if any(p.id == "files" for p in v.panels)] == ["Robin Vale"]


async def test_an_account_that_does_not_answer_is_just_left_out(
    filled: Session, db_session_factory: sessionmaker[Session]
) -> None:
    workshop, fakes, shown = make(db_session_factory)
    fakes.broken = True
    await workshop.open("Kite", NOW)
    await workshop.settled()
    assert "calendar" not in titles(shown) and "github" in titles(shown)


async def test_without_a_topic_there_is_a_choice(filled: Session, db_session_factory: sessionmaker[Session]) -> None:
    workshop, _, shown = make(db_session_factory)
    await workshop.open(None, NOW)
    assert shown[0].topic is None
    panels = {p.id: p for p in shown[0].panels}
    assert [r.topic for r in panels["projects"].rows] == ["projects:Kite"]
    areas = {r.topic for r in panels["areas"].rows}
    assert "health" in areas and "skills" not in areas  # nothing on record there, so nothing to press


async def test_health_is_numbers_with_their_days(
    db_session: Session, db_session_factory: sessionmaker[Session]
) -> None:
    from zoneinfo import ZoneInfo

    for back, hours in ((1, 7.0), (0, 8.0)):
        metric_repo.put(
            db_session,
            area="sleep",
            name="hours",
            day=(NOW - timedelta(days=back)).date(),
            tz=ZoneInfo("UTC"),
            value=hours,
            unit="h",
            source="test",
        )
    workshop, _, shown = make(db_session_factory)
    await workshop.open("how I've been sleeping", NOW)
    sleep = next(p for p in shown[0].panels if p.id == "sleep:hours")
    assert sleep.trend is not None and sleep.trend.points[-2:] == [7.0, 8.0]


async def test_a_kind_spreads_out_all_of_its_records(
    filled: Session, db_session_factory: sessionmaker[Session]
) -> None:
    workshop, _, shown = make(db_session_factory)
    await workshop.open("my goals", NOW)
    assert [p.title for p in shown[0].panels] == ["Fly the kite by May"]


async def test_nothing_known_says_so(db_session: Session, db_session_factory: sessionmaker[Session]) -> None:
    workshop, fakes, shown = make(db_session_factory)
    fakes.memories = []
    with pytest.raises(ToolFailure):
        await workshop.open("zeppelin", NOW)
    assert shown == []


async def test_only_what_is_on_the_screen_can_be_opened(
    filled: Session, db_session_factory: sessionmaker[Session]
) -> None:
    workshop, fakes, shown = make(db_session_factory)
    await workshop.open("Kite", NOW)
    await workshop.settled()
    row = next(r for v in shown for p in v.panels if p.id == "files" for r in p.rows)
    assert row.opens and await workshop.launch(row.opens, NOW)
    assert fakes.opened == [r"D:\code\kite"]
    assert not await workshop.launch(r"C:\Windows\System32\cmd.exe", NOW)
    assert len(fakes.opened) == 1


async def test_she_opens_and_closes_it(filled: Session, db_session_factory: sessionmaker[Session]) -> None:
    workshop, _, shown = make(db_session_factory)
    tool = workshop_tool(workshop)
    ctx = ToolContext(session_id=1, now=NOW, timezone="UTC", location=None)
    args: dict[str, Any] = {"topic": "Kite"}
    said = await tool.handler(args, ctx)
    assert "Kite" in said and "longer tail" not in said  # she looks things up herself if she needs them
    await tool.handler({"close": True}, ctx)
    assert shown[-1].closed
    await workshop.settled()
    assert shown[-1].closed


async def test_no_screen_no_workshop(filled: Session, db_session_factory: sessionmaker[Session]) -> None:
    workshop, _, _ = make(db_session_factory)
    workshop.show = lambda view: False
    ctx = ToolContext(session_id=1, now=NOW, timezone="UTC", location=None)
    with pytest.raises(ToolFailure):
        await workshop_tool(workshop).handler({"topic": "Kite"}, ctx)
