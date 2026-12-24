"""Habits and Today over HTTP, and the same habits through THEA's tools. Synthetic data."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from connector_fakes import CTX, Tokens, by_name
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.integrations.google_calendar import GoogleCalendar
from thea_agent.main import create_app
from thea_agent.stats.habits import HabitBook, habit_tools
from thea_agent.stats.today import agenda
from thea_agent.tools.registry import ToolFailure
from thea_db.models.identity import HabitLogs
from thea_db.models.thea import Config, Integrations, Tools

pytestmark = pytest.mark.integration

AUTH = {"Authorization": "Bearer test-token"}
ZONE = "Pacific/Auckland"  # far from UTC, so a UTC "today" would show up as a bug


@pytest.fixture
def client(
    db_session: Session, db_session_factory: sessionmaker[Session], db_engine: Engine, redis_url: str, redis_client: Any
) -> Iterator[TestClient]:
    db_session.execute(insert(Config).values(timezone=ZONE))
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
    with TestClient(app, headers=AUTH) as c:
        yield c


def add(client: TestClient, name: str = "Read", frequency: str = "daily") -> dict[str, Any]:
    response = client.post("/api/v1/habits/create", json={"name": name, "frequency": frequency})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def local_today() -> str:
    return datetime.now(UTC).astimezone(ZoneInfo(ZONE)).date().isoformat()


def test_check_off_and_undo(client: TestClient, db_session: Session) -> None:
    habit = add(client)
    assert (habit["streak"], habit["due"], habit["today"], habit["frequency"]) == (0, True, None, "daily")
    log = {"habit_id": habit["id"]}
    assert client.post("/api/v1/habits/log", json=log).json()["streak"] == 1
    client.post("/api/v1/habits/log", json=log)  # a double tap is still one entry
    [day] = db_session.execute(select(HabitLogs.day)).scalars()
    assert day.isoformat() == local_today()
    undone = client.post("/api/v1/habits/log", json={**log, "status": "clear"}).json()
    assert (undone["today"], undone["streak"]) == (None, 0)


def test_yesterday_can_be_filled_in_but_not_tomorrow_or_last_month(client: TestClient) -> None:
    habit = add(client)
    today = datetime.fromisoformat(local_today())

    def log(offset: int) -> Any:
        day = (today + timedelta(days=offset)).date().isoformat()
        return client.post("/api/v1/habits/log", json={"habit_id": habit["id"], "day": day})

    assert log(-1).json()["streak"] == 1
    for offset in (1, -30):
        refused = log(offset)
        assert refused.status_code == 400 and "last week" in refused.json()["detail"]


def test_names_are_unique_and_archiving_keeps_the_history(client: TestClient) -> None:
    habit = add(client, "Read")
    client.post("/api/v1/habits/log", json={"habit_id": habit["id"]})
    again = client.post("/api/v1/habits/create", json={"name": " read ", "frequency": "daily"})
    assert again.status_code == 400 and "already" in again.json()["detail"]
    assert client.post(f"/api/v1/habits/archive?id={habit['id']}").status_code == 200
    assert client.post("/api/v1/habits/list", json={}).json()["total"] == 0
    assert client.post("/api/v1/habits/log", json={"habit_id": habit["id"]}).status_code == 404
    back = add(client, "read", "weekdays")
    assert (back["id"], back["done_30"], back["frequency"]) == (habit["id"], 1, "weekdays")


def test_bad_requests(client: TestClient) -> None:
    assert client.post("/api/v1/habits/log", json={"habit_id": 999}).status_code == 404
    assert client.post("/api/v1/habits/archive?id=999").status_code == 404
    odd = client.post("/api/v1/habits/create", json={"name": "Read", "frequency": "sometimes"})
    assert odd.status_code == 400 and "3 times a week" in odd.json()["detail"]
    assert client.post("/api/v1/habits/create", json={"name": "  ", "frequency": "daily"}).status_code == 422


def test_listing_pages_and_searches(client: TestClient) -> None:
    for name in ("Read", "Run", "Stretch"):
        add(client, name)
    page = client.post("/api/v1/habits/list", json={"limit": 2}).json()
    assert ([h["name"] for h in page["items"]], page["total"], page["has_more"]) == (["Read", "Run"], 3, True)
    found = client.post("/api/v1/habits/list", json={"search": "STR"}).json()
    assert [h["name"] for h in found["items"]] == ["Stretch"]


def test_today_has_the_local_date_due_habits_and_an_honest_agenda(client: TestClient) -> None:
    add(client, "Read")
    add(client, "Someday", "anytime")
    today = client.get("/api/v1/today").json()
    assert (today["date"], today["timezone"]) == (local_today(), ZONE)
    assert [h["name"] for h in today["habits"]] == ["Read"]
    assert today["agenda"] == {"state": "not_connected", "items": []} and today["news"] == []


async def test_the_agenda_is_todays_events_without_declined_ones(
    db_session: Session, db_session_factory: sessionmaker[Session]
) -> None:
    iid = db_session.execute(
        insert(Integrations).values(name="google_calendar", enabled=True, status="connected").returning(Integrations.id)
    ).scalar_one()
    db_session.execute(insert(Tools).values(name="calendar_manage", enabled=True, integration_id=iid))
    no = [{"self": True, "responseStatus": "declined"}]
    timed = {"start": {"dateTime": "2026-12-24T19:00:00Z"}, "end": {"dateTime": "2026-12-24T20:00:00Z"}}
    all_day = {"start": {"date": "2026-12-24"}, "end": {"date": "2026-12-25"}}
    items = [{"summary": "Off", **all_day}, {"summary": "Lunch", **timed}, {"summary": "No", **timed, "attendees": no}]
    status = 200

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"items": items})

    calendar = GoogleCalendar(Tokens(), httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    found = await agenda(calendar, db_session_factory, CTX.now, ZoneInfo("America/New_York"))
    assert found.state == "ok" and [(i.title, i.all_day) for i in found.items] == [("Off", True), ("Lunch", False)]

    status = 500
    assert (await agenda(calendar, db_session_factory, CTX.now, ZoneInfo("UTC"))).state == "unavailable"
    db_session.execute(update(Tools).values(enabled=False))
    assert (await agenda(calendar, db_session_factory, CTX.now, ZoneInfo("UTC"))).state == "not_connected"


async def test_her_tools_use_the_same_habits(db_session: Session, db_session_factory: sessionmaker[Session]) -> None:
    db_session.execute(insert(Config).values(timezone="America/New_York"))
    tools = by_name(habit_tools(HabitBook(db_session_factory)))
    assert "No habits" in await tools["habits_list"].handler({}, CTX)
    await tools["habit_add"].handler({"name": "Morning run", "frequency": "weekdays"}, CTX)
    await tools["habit_add"].handler({"name": "Evening run", "frequency": "daily"}, CTX)
    said = await tools["habit_log"].handler({"habit": "morning"}, CTX)
    assert "Morning run" in said and "1 day" in said
    with pytest.raises(ToolFailure, match="Evening run, Morning run"):
        await tools["habit_log"].handler({"habit": "run"}, CTX)
    listed = await tools["habits_list"].handler({}, CTX)
    assert "Morning run (weekdays): done today" in listed and "Evening run (daily): due today" in listed
    assert not tools["habits_list"].writes and tools["habit_log"].act_then_tell
