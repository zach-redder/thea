"""Reminders and timers: setting them in Zach's own time, being told once, and nothing getting lost."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from connector_fakes import CTX, by_name
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.push import Note
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.main import create_app
from thea_agent.scheduler.reminders import MAX_OPEN, ReminderBook, reminder_tools
from thea_agent.tools.registry import ToolFailure, ToolSpec
from thea_db.models.thea import Config

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 24, 20, 0, tzinfo=UTC)  # 15:00 in New York
CONTEXT = replace(CTX, now=NOW, timezone="America/New_York")


class FakeNotifier:
    def __init__(self) -> None:
        self.notes: list[Note] = []
        self.devices = 1

    async def notify(self, note: Note, *, ttl_s: int) -> int:
        self.notes.append(note)
        return self.devices


@pytest.fixture
def phone() -> FakeNotifier:
    return FakeNotifier()


@pytest.fixture
def book(db_session_factory: sessionmaker[Session], phone: FakeNotifier) -> ReminderBook:
    return ReminderBook(db_session_factory, phone)


@pytest.fixture
def tools(book: ReminderBook) -> dict[str, ToolSpec]:
    return by_name(reminder_tools(book))


async def test_a_time_is_read_on_zachs_clock(tools: dict[str, ToolSpec], book: ReminderBook) -> None:
    said = await tools["reminder_set"].handler({"text": "Call the bank", "at": "2026-12-28T09:30"}, CONTEXT)
    assert "Mon 28 Dec, 09:30" in said and "Call the bank" in said
    [reminder] = await book.open()
    assert reminder.due_at == datetime(2026, 12, 28, 14, 30, tzinfo=UTC)


async def test_a_timer_counts_from_now(tools: dict[str, ToolSpec], book: ReminderBook) -> None:
    await tools["reminder_set"].handler({"text": "Pasta", "in_minutes": 0.5}, CONTEXT)
    [reminder] = await book.open()
    assert reminder.due_at == NOW + timedelta(seconds=30)


@pytest.mark.parametrize(
    "when",
    [
        {},
        {"at": "2026-12-28T09:30", "in_minutes": 5},
        {"at": "2026-12-24T14:59"},  # already past on his clock, though not in UTC terms
        {"at": "2026-02-31T09:00"},
        {"at": "2099-01-01T09:00"},
    ],
)
async def test_a_time_that_makes_no_sense_is_explained(
    tools: dict[str, ToolSpec], book: ReminderBook, when: dict[str, Any]
) -> None:
    with pytest.raises(ToolFailure):
        await tools["reminder_set"].handler({"text": "x", **when}, CONTEXT)
    assert await book.open() == []


async def test_clearing_by_name_or_number_asks_when_unsure(tools: dict[str, ToolSpec], book: ReminderBook) -> None:
    for text in ("Call the bank", "Call the dentist"):
        await tools["reminder_set"].handler({"text": text, "in_minutes": 60}, CONTEXT)
    with pytest.raises(ToolFailure, match="dentist"):
        await tools["reminder_clear"].handler({"reminder": "call"}, CONTEXT)
    await tools["reminder_clear"].handler({"reminder": "the bank"}, CONTEXT)
    [left] = await book.open()
    assert left.text == "Call the dentist"
    listed = await tools["reminders_list"].handler({}, CONTEXT)
    assert f"#{left.id}" in listed and "16:00" in listed
    await tools["reminder_clear"].handler({"reminder": f"#{left.id}"}, CONTEXT)
    assert await book.open() == []


async def test_told_once_when_due_and_still_listed_until_ticked_off(book: ReminderBook, phone: FakeNotifier) -> None:
    reminder = await book.add("Pasta", NOW + timedelta(minutes=1), NOW)
    await book.fire(NOW + timedelta(seconds=59))
    assert phone.notes == []
    await book.fire(NOW + timedelta(seconds=61))
    await book.fire(NOW + timedelta(hours=5))
    [note] = phone.notes
    assert note.body == "Pasta" and note.url == "/today" and note.tag == f"reminder-{reminder.id}"
    assert [r.text for r in await book.open()] == ["Pasta"]


async def test_a_cleared_reminder_never_fires(book: ReminderBook, phone: FakeNotifier) -> None:
    reminder = await book.add("Pasta", NOW + timedelta(minutes=1), NOW)
    assert await book.clear(reminder.id, NOW) and not await book.clear(reminder.id, NOW)
    await book.fire(NOW + timedelta(hours=1))
    assert phone.notes == []


async def test_an_unreachable_phone_is_retried_for_an_hour(book: ReminderBook, phone: FakeNotifier) -> None:
    phone.devices = 0
    await book.add("Pasta", NOW, NOW)
    for seconds in (0, 5, 61):
        await book.fire(NOW + timedelta(seconds=seconds))
    assert len(phone.notes) == 2  # not again after 5 seconds, but again after a minute
    await book.fire(NOW + timedelta(minutes=61))
    await book.fire(NOW + timedelta(minutes=70))
    assert len(phone.notes) == 3


async def test_a_reminder_missed_while_the_server_was_off_still_arrives(
    book: ReminderBook, phone: FakeNotifier
) -> None:
    await book.add("Pasta", NOW, NOW)
    await book.fire(NOW + timedelta(days=1))
    assert [n.body for n in phone.notes] == ["Pasta"]


async def test_there_is_a_limit_on_open_reminders(book: ReminderBook) -> None:
    for i in range(MAX_OPEN):
        await book.add(f"n{i}", NOW + timedelta(minutes=5), NOW)
    with pytest.raises(ToolFailure):
        await book.add("one more", NOW + timedelta(minutes=5), NOW)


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


async def test_today_shows_overdue_and_todays_reminders_until_done(client: TestClient, book: ReminderBook) -> None:
    now = datetime.now(UTC)
    late = await book.add("Late", now - timedelta(days=2), now)
    await book.add("Next week", now + timedelta(days=7), now)
    [shown] = client.get("/api/v1/today").json()["reminders"]
    assert (shown["id"], shown["text"]) == (late.id, "Late")
    assert client.post(f"/api/v1/reminders/done?id={late.id}").json() == {"done": True}
    assert client.get("/api/v1/today").json()["reminders"] == []
    assert client.post("/api/v1/reminders/done?id=999").json() == {"done": False}
