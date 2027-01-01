"""Zach's own tasks: adding, checking off, daily ones coming back, and the order they're in. Synthetic data."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from connector_fakes import CTX, by_name
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.focus.tasks import MAX_OPEN, TaskBook, TaskError, UnknownTask, task_tools
from thea_agent.main import create_app
from thea_agent.tools.registry import ToolFailure, ToolSpec
from thea_db.models.thea import Config

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 29, 2, 0, tzinfo=UTC)  # Monday the 28th, 21:00 in New York
MONDAY = date(2026, 12, 28)
CONTEXT = replace(CTX, now=NOW, timezone="America/New_York")
DAY = timedelta(days=1)


@pytest.fixture
def book(db_session: Session, db_session_factory: sessionmaker[Session]) -> TaskBook:
    db_session.execute(insert(Config).values(timezone="America/New_York"))
    db_session.commit()
    return TaskBook(db_session_factory)


@pytest.fixture
def tools(book: TaskBook) -> dict[str, ToolSpec]:
    return by_name(task_tools(book))


async def titles(book: TaskBook, now: datetime = NOW) -> list[str]:
    return [t.title for t in await book.open(now)]


async def test_a_task_needs_only_a_title(book: TaskBook) -> None:
    task = await book.add("  Write   the intro ", NOW)
    assert (task.title, task.due_on, task.state) == ("Write the intro", None, "open")
    assert await titles(book) == ["Write the intro"]


async def test_what_presses_most_comes_first(book: TaskBook) -> None:
    await book.add("whenever", NOW)
    await book.add("next week", NOW, due_on=MONDAY + 7 * DAY)
    await book.add("matters", NOW, important=True)
    await book.add("today", NOW, due_on=MONDAY)
    await book.add("late", NOW, due_on=MONDAY - DAY)
    await book.add("today and matters", NOW, due_on=MONDAY, important=True)
    order = ["late", "today and matters", "today", "matters", "next week", "whenever"]
    assert await titles(book) == order
    assert [t.pressing for t in await book.open(NOW)] == [True, True, True, False, False, False]


async def test_done_is_done_and_can_be_undone(book: TaskBook) -> None:
    task = await book.add("Write the intro", NOW)
    assert (await book.settle(task.id, "done", NOW)).state == "done"
    assert await titles(book) == []
    assert [t.title for t in await book.done_today(NOW)] == ["Write the intro"]
    assert await book.done_today(NOW + DAY) == []
    assert (await book.settle(task.id, "open", NOW)).state == "open"
    assert await titles(book) == ["Write the intro"]


async def test_a_daily_task_is_back_the_next_day_and_doesnt_pile_up(book: TaskBook) -> None:
    task = await book.add("Clear the inbox", NOW, repeats="Weekdays")
    [shown] = await book.open(NOW)
    assert shown.pressing and shown.repeats == "weekdays"
    await book.settle(task.id, "done", NOW)
    assert await titles(book) == []
    assert await titles(book, NOW + DAY) == ["Clear the inbox"]
    assert await titles(book, NOW + 3 * DAY) == ["Clear the inbox"]  # two missed days are still one task
    assert await titles(book, NOW + 5 * DAY) == []  # Saturday
    [settled] = await book.done_today(NOW)
    assert settled.state == "done"
    await book.settle(task.id, "open", NOW)
    assert await titles(book) == ["Clear the inbox"]


async def test_a_daily_task_can_be_ended(book: TaskBook) -> None:
    task = await book.add("Clear the inbox", NOW, repeats="daily")
    await book.settle(task.id, "removed", NOW)
    assert await titles(book, NOW + DAY) == [] and await book.done_today(NOW) == []


async def test_every_day_it_can_repeat_on_is_a_day(book: TaskBook) -> None:
    for wrong in ("3 times a week", "now and then"):
        with pytest.raises(TaskError):
            await book.add("x", NOW, repeats=wrong)
    with pytest.raises(TaskError):  # its days are its due dates
        await book.add("x", NOW, repeats="daily", due_on=MONDAY)


async def test_changing_one_leaves_the_rest_of_it_alone(book: TaskBook) -> None:
    task = await book.add("Intro", NOW, due_on=MONDAY, project="Thesis", minutes=45)
    changed = await book.change(task.id, NOW, title="Write the intro", due_on=None)
    assert (changed.title, changed.due_on, changed.project, changed.minutes) == ("Write the intro", None, "Thesis", 45)
    with pytest.raises(UnknownTask):
        await book.change(9999, NOW, title="x")
    with pytest.raises(TaskError):
        await book.change(task.id, NOW, title="  ")


async def test_the_same_open_task_isnt_added_twice(book: TaskBook) -> None:
    await book.add("Write the intro", NOW)
    with pytest.raises(TaskError, match="already"):
        await book.add("write the INTRO", NOW)


async def test_what_was_found_elsewhere_comes_in_once(book: TaskBook) -> None:
    found: dict[str, Any] = {"source": "github", "source_id": "me/app#4", "source_url": "https://example.com/4"}
    task = await book.bring_in("Fix the login", NOW, **found)
    assert task is not None and task.source == "github"
    assert await book.bring_in("Fix the login page", NOW, **found) is None
    await book.settle(task.id, "removed", NOW)
    assert await book.bring_in("Fix the login", NOW, **found) is None  # he didn't want it
    assert await book.bring_in("Fix the login", NOW, source="notion", source_id="p1") is not None


async def test_there_is_a_limit(book: TaskBook, monkeypatch: pytest.MonkeyPatch) -> None:
    assert MAX_OPEN >= 200
    monkeypatch.setattr("thea_agent.focus.tasks.MAX_OPEN", 1)
    await book.add("a", NOW)
    with pytest.raises(TaskError):
        await book.add("b", NOW)
    assert await book.bring_in("b", NOW, source="notion", source_id="p1") is None


async def test_her_tools(tools: dict[str, ToolSpec], book: TaskBook) -> None:
    assert "nothing" in (await tools["tasks_list"].handler({}, CONTEXT)).lower()
    said = await tools["task_add"].handler({"title": "Write the intro", "due": "2026-12-28", "minutes": 45}, CONTEXT)
    assert "due today" in said
    await tools["task_add"].handler({"title": "Write to Sam"}, CONTEXT)
    listed = await tools["tasks_list"].handler({}, CONTEXT)
    assert listed.index("intro") < listed.index("Sam") and "about 45 min" in listed
    with pytest.raises(ToolFailure, match="Which"):
        await tools["task_update"].handler({"task": "write", "do": "done"}, CONTEXT)
    await tools["task_update"].handler({"task": "sam", "do": "done"}, CONTEXT)
    listed = await tools["tasks_list"].handler({}, CONTEXT)
    assert "Done today: Write to Sam" in listed
    await tools["task_update"].handler({"task": "sam", "do": "reopen"}, CONTEXT)
    assert len(await book.open(NOW)) == 2
    await tools["task_update"].handler({"task": "intro", "due": "none", "title": "Draft the intro"}, CONTEXT)
    [_, intro] = sorted(await book.open(NOW), key=lambda t: t.title, reverse=True)
    assert (intro.title, intro.due_on) == ("Draft the intro", None)
    with pytest.raises(ToolFailure):
        await tools["task_update"].handler({"task": "intro"}, CONTEXT)
    with pytest.raises(ToolFailure):
        await tools["task_add"].handler({"title": "x", "due": "2026-02-31"}, CONTEXT)


async def test_what_she_adds_is_for_today_unless_told_otherwise(tools: dict[str, ToolSpec], book: TaskBook) -> None:
    add = tools["task_add"].handler
    await add({"title": "Call the bank"}, CONTEXT)
    await add({"title": "Learn the cello", "due": "none"}, CONTEXT)
    await add({"title": "Stretch", "repeats": "daily"}, CONTEXT)
    found = {t.title: t for t in await book.open(CONTEXT.now)}
    assert found["Call the bank"].pressing and not found["Call the bank"].late
    assert found["Learn the cello"].due_on is None and not found["Learn the cello"].pressing
    assert found["Stretch"].repeats and found["Stretch"].due_on is None


def test_she_never_asks_before_using_them(tools_only: dict[str, ToolSpec]) -> None:
    assert all(t.act_then_tell for t in tools_only.values() if t.writes)


@pytest.fixture
def tools_only(db_session_factory: sessionmaker[Session]) -> dict[str, ToolSpec]:
    return by_name(task_tools(TaskBook(db_session_factory)))


@pytest.fixture
def client(
    db_session: Session, db_session_factory: sessionmaker[Session], db_engine: Engine, redis_url: str, redis_client: Any
) -> Iterator[TestClient]:
    db_session.execute(insert(Config).values(timezone="Pacific/Auckland"))
    services = assemble_services(
        engine=db_engine,
        session_factory=db_session_factory,
        redis=AsyncRedis.from_url(redis_url, decode_responses=True),
        llm=_NoKeyLLM(),
        extraction_llm=_NoKeyLLM(),
        embedder=None,
    )
    settings = Settings(thea_api_token=SecretStr("test-token"), environment="test")
    app = create_app(settings, services=services)
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as c:
        yield c


def test_over_http(client: TestClient) -> None:
    today = client.get("/api/v1/today").json()["date"]
    made = client.post("/api/v1/tasks/create", json={"title": "Write the intro", "due_on": today})
    assert made.status_code == 200, made.text
    task = made.json()
    client.post("/api/v1/tasks/create", json={"title": "Some day"})
    assert [t["title"] for t in client.get("/api/v1/today").json()["tasks"]] == ["Write the intro"]
    listed = client.post("/api/v1/tasks/list", json={}).json()
    assert listed["today"] == today
    assert [t["title"] for t in listed["items"]] == ["Write the intro", "Some day"] and listed["done"] == []

    changed = client.post("/api/v1/tasks/update", json={"id": task["id"], "important": True, "due_on": None}).json()
    assert (changed["important"], changed["due_on"], changed["title"]) == (True, None, "Write the intro")
    done = client.post("/api/v1/tasks/settle", json={"id": task["id"], "state": "done"}).json()
    assert done["state"] == "done"
    listed = client.post("/api/v1/tasks/list", json={"search": "INTRO"}).json()
    assert listed["items"] == [] and [t["title"] for t in listed["done"]] == ["Write the intro"]

    assert client.post("/api/v1/tasks/settle", json={"id": 9999, "state": "done"}).status_code == 404
    assert client.post("/api/v1/tasks/create", json={"title": "x", "repeats": "sometimes"}).status_code == 400
    assert client.post("/api/v1/tasks/create", json={"title": " "}).status_code == 422
    assert client.post("/api/v1/tasks/list", json={}, headers={"Authorization": "Bearer no"}).status_code == 401
