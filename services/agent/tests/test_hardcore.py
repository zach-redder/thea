"""A hardcore session: over when the time is up or the task is really done, and nothing else ends it (docs/focus.md)."""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from connector_fakes import CTX, by_name
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker
from test_focus import FEED, NOW, Desk, Set, desk, go  # noqa: F401 -- desk is a fixture

from thea_agent.channels.browser import BrowserLink
from thea_agent.focus.proof import Check, Proof
from thea_agent.focus.session import Focus, Locked, focus_tools
from thea_agent.focus.tasks import NotYet, Task, TaskBook, TaskError, task_tools
from thea_agent.integrations.google_calendar import Event
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.runtime import switches
from thea_contracts import BrowserText
from thea_db.db import transaction

DOC = ("https://docs.example.com/kites", "Kites - Docs")


class Judge:
    def __init__(self) -> None:
        self.answer: Check | None = Check(done=False, why="The page is still empty")
        self.asked: list[Any] = []

    async def structured(self, request: Any, **_: Any) -> Any:
        self.asked.append(request.messages[0]["content"])
        if self.answer is None:
            raise LLMUnavailable("down")
        return self.answer


class Hard:
    def __init__(self, focus: Focus, around: Desk, book: TaskBook, link: BrowserLink, judge: Judge) -> None:
        self.focus, self.around, self.book, self.link, self.judge = focus, around, book, link, judge
        self.events: list[Event] = []

    async def lock(self, *titles: str, minutes: int | None = 60, estimate: int | None = None) -> list[Task]:
        tasks = [await self.book.add(t, NOW, minutes=estimate) for t in titles or ("Write about kites",)]
        await self.focus.start([t.id for t in tasks], NOW, minutes=minutes, hardcore=True)
        return tasks

    def later(self, minutes: float) -> datetime:
        self.around.now = NOW + timedelta(minutes=minutes)
        return self.around.now


@pytest.fixture
async def hard(desk: Set, db_session_factory: sessionmaker[Session]) -> AsyncIterator[Hard]:  # noqa: F811
    focus, around, book, link = desk
    judge = Judge()
    it = Hard(focus, around, book, link, judge)

    async def picture() -> str | None:
        return "UElD"

    async def events(begin: datetime, end: datetime) -> list[Event]:
        return [e for e in it.events if isinstance(e.start, datetime) and e.start < end]

    async def read(limit_s: float = 2.0) -> BrowserText | None:
        front = focus._front
        return BrowserText(asked=CTX_ID, url=front.target, title=front.title, text="Kites fly.") if front else None

    link.read = read  # type: ignore[method-assign]
    focus.proof = Proof(db_session_factory, judge, link, glance=picture, events=events)
    yield it


CTX_ID = UUID(int=0)


async def test_no_way_out_before_the_time_is_up(hard: Hard) -> None:
    [task] = await hard.lock()
    now = hard.later(10)
    with pytest.raises(Locked, match="hardcore"):
        await hard.focus.end()
    with pytest.raises(Locked):  # another session would be a way out
        await hard.focus.start([(await hard.book.add("Nap", now)).id], now)
    await hard.focus._protocols.end(replace(CTX, now=now))
    await hard.focus._protocols.begin("movie night", replace(CTX, now=now))
    with pytest.raises(TaskError):
        await hard.book.settle(task.id, "removed", now)
    for easier in ({"title": "Sit"}, {"notes": "Done already"}, {"repeats": "mon"}, {"minutes": 1}):
        with pytest.raises(TaskError):
            await hard.book.change(task.id, now, **easier)
    await hard.book.change(task.id, now, title=task.title, notes=None, important=True)  # the same thing to do
    state = await hard.focus.state()
    assert state is not None and state.locked and [t.title for t in state.tasks] == ["Write about kites"]
    await hard.focus.fire(hard.later(61))
    assert await hard.focus.state() is None


async def test_it_always_has_an_end(hard: Hard) -> None:
    await hard.lock(minutes=None, estimate=30)
    state = await hard.focus.state()
    assert state is not None and state.until == NOW + timedelta(minutes=30)


async def test_it_survives_a_restart(hard: Hard) -> None:
    await hard.lock()
    hard.focus._on, hard.focus._loaded = None, False
    with pytest.raises(Locked):
        await hard.focus.end()


async def test_checking_off_takes_proof(hard: Hard) -> None:
    [task] = await hard.lock(estimate=60)
    await go(hard.focus, DOC)
    hard.later(5)
    await hard.focus.watch()
    await go(hard.focus, FEED)
    now = hard.later(9)
    with pytest.raises(NotYet, match="still empty"):
        await hard.book.settle(task.id, "done", now)
    assert (await hard.focus.state()) is not None
    said = str(hard.judge.asked[0])
    for fact in ("Write about kites", "60 min", "9 min", "Kites - Docs", "Kites fly.", "UElD", "1 distraction"):
        assert fact in said
    with pytest.raises(NotYet, match="minute"):  # not again right away
        await hard.book.settle(task.id, "done", now)
    assert len(hard.judge.asked) == 1
    hard.judge.answer = Check(done=True, why="")
    await hard.book.settle(task.id, "done", now, said="I wrote it on paper")  # that's news
    assert "I wrote it on paper" in str(hard.judge.asked[1])
    await hard.focus.fire(now)
    assert await hard.focus.state() is None  # done: over before the time


async def test_other_tasks_need_none(hard: Hard) -> None:
    await hard.lock()
    other = await hard.book.add("Water the plants", NOW)
    await hard.book.settle(other.id, "done", NOW)
    assert hard.judge.asked == []


async def test_without_the_model_time_decides(hard: Hard) -> None:
    hard.judge.answer = None
    [task] = await hard.lock(estimate=40)
    with pytest.raises(NotYet):
        await hard.book.settle(task.id, "done", hard.later(10))
    await hard.book.settle(task.id, "done", hard.later(30))


async def test_an_appointment_opens_it(hard: Hard) -> None:
    await hard.lock()
    start = NOW + timedelta(minutes=30)
    hard.events = [Event("Dentist", start, start + timedelta(hours=1), None, declined=False, free=False)]
    await hard.focus.fire(hard.later(15))
    with pytest.raises(Locked):
        await hard.focus.end()
    await hard.focus.fire(hard.later(21))
    state = await hard.focus.state()
    assert state is not None and not state.locked and state.free_for == "Dentist"
    assert "over" in await hard.focus.end()


async def test_what_was_on_when_it_started_does_not(hard: Hard) -> None:
    hard.events = [Event("Study", NOW, NOW + timedelta(hours=2), None, declined=False, free=False)]
    await hard.lock()
    await hard.focus.fire(hard.later(5))
    with pytest.raises(Locked):
        await hard.focus.end()


async def test_a_feed_cannot_be_talked_back_in(hard: Hard) -> None:
    await hard.lock()
    await go(hard.focus, FEED)
    await hard.focus.fine(FEED[0], FEED[1], whole_site=True)
    await go(hard.focus, FEED)
    assert len(hard.around.covered) == 2
    with pytest.raises(Locked):
        await hard.focus.fine_last()
    hard.focus.app_in_front("hades2.exe", "Hades II", True)
    await hard.focus.settled()
    with pytest.raises(Locked):
        await hard.focus.fine_last()


async def test_her_tools_hold_it_too(hard: Hard) -> None:
    ctx = replace(CTX, now=NOW, read_outside=set())
    await hard.book.add("Write about kites", NOW)
    tools = by_name([*focus_tools(hard.focus, hard.book), *task_tools(hard.book)])
    said = await tools["focus_start"].handler({"tasks": ["kites"], "minutes": 60, "hardcore": True}, ctx)
    assert "ardcore" in said
    ctx = replace(ctx, now=hard.later(5))
    with pytest.raises(Locked):
        await tools["focus_change"].handler({"do": "end"}, ctx)
    with pytest.raises(NotYet):
        await tools["task_update"].handler({"task": "kites", "do": "done", "how": "On paper"}, ctx)
    assert "On paper" in str(hard.judge.asked[0])
    assert "task_update" in ctx.read_outside  # the reason may quote a page


async def test_an_ordinary_session_ends_as_ever(hard: Hard) -> None:
    task = await hard.book.add("Write about kites", NOW)
    await hard.focus.start([task.id], NOW)
    await hard.book.settle(task.id, "done", NOW)
    assert hard.judge.asked == []
    assert "over" in await hard.focus.end()


def _set(factory: sessionmaker[Session], *, looks: bool = True, private: bool = False) -> None:
    with transaction(factory) as session:
        switches.switch(session, switches.LOOKS, looks, at=NOW)
        session.execute(text("UPDATE thea.config SET privacy_mode = :p"), {"p": private})


async def test_with_looking_off_no_page_is_read(hard: Hard, db_session_factory: sessionmaker[Session]) -> None:
    _set(db_session_factory, looks=False)
    [task] = await hard.lock()
    await go(hard.focus, DOC)
    await hard.focus.watch()
    with pytest.raises(NotYet):
        await hard.book.settle(task.id, "done", hard.later(9))
    said = str(hard.judge.asked[0])
    assert "Kites fly." not in said and "UElD" not in said


@pytest.mark.parametrize("change", [{"looks": False}, {"private": True}])
async def test_switching_it_off_forgets_what_was_seen(
    hard: Hard, db_session_factory: sessionmaker[Session], change: dict[str, bool]
) -> None:
    [task] = await hard.lock()
    await go(hard.focus, DOC)
    await hard.focus.watch()
    await go(hard.focus, FEED)  # nothing worth a look any more
    _set(db_session_factory, **change)
    with pytest.raises(NotYet):
        await hard.book.settle(task.id, "done", hard.later(9))
    _set(db_session_factory)
    with pytest.raises(NotYet):  # back on, and still gone
        await hard.book.settle(task.id, "done", hard.later(12))
    assert hard.judge.asked and all("Kites fly." not in str(a) and "UElD" not in str(a) for a in hard.judge.asked)
