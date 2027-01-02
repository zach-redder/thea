"""Stats, life log and phone over HTTP, and get_stats reading the very same numbers. Synthetic data."""

import base64
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from connector_fakes import FakeService, Tokens
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.api.v1 import stats
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.machine import Disk, Machine
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.integrations.garmin import Garmin
from thea_agent.integrations.github import GitHub
from thea_agent.integrations.google_calendar import GoogleCalendar
from thea_agent.main import create_app
from thea_agent.stats.collectors import CalendarLoad, GarminNumbers, GitHubActivity
from thea_agent.stats.numbers import StatsBook, stats_tool
from thea_agent.tools.registry import ToolContext
from thea_db.models.stats import Metrics
from thea_db.models.thea import (
    Config,
    Conversations,
    FocusSessions,
    Integrations,
    Memories,
    Messages,
    Tasks,
    Tools,
)

pytestmark = pytest.mark.integration

ZONE = ZoneInfo("Pacific/Auckland")
NOW = datetime.now(UTC)
TODAY = NOW.astimezone(ZONE).date()
AUTH = {"Authorization": "Bearer test-token"}


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


@pytest.fixture
def client(
    db_session: Session, db_session_factory: sessionmaker[Session], db_engine: Engine, redis_url: str, redis_client: Any
) -> Iterator[TestClient]:
    db_session.execute(insert(Config).values(timezone=ZONE.key, privacy_mode=False))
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


def sample(client: TestClient, value: float, days: int = 0, area: str = "sleep", name: str = "hours") -> httpx.Response:
    body = {"samples": [{"area": area, "name": name, "value": value, "day": ago(days)}]}
    response: Any = client.post("/api/v1/metrics/log", json=body)
    found: httpx.Response = response
    return found


def series(client: TestClient, area: str, range: str = "7d") -> dict[str, dict[str, Any]]:
    response = client.get(f"/api/v1/stats/series?area={area}&range={range}")
    assert response.status_code == 200, response.text
    return {s["name"]: s for s in response.json()["series"]}


def test_health_numbers_land_on_the_local_day_and_a_resend_replaces(client: TestClient, db_session: Session) -> None:
    assert sample(client, 6).json() == {"saved": 1}
    sample(client, 7.5)
    sample(client, 8.5, days=1)
    assert len(db_session.execute(select(Metrics.id)).all()) == 2
    sleep = series(client, "sleep")["hours"]
    assert [p["day"] for p in sleep["points"]] == [ago(n) for n in (6, 5, 4, 3, 2, 1, 0)]
    # Days without a sample are gaps, never zeros: no data isn't "slept 0 hours".
    assert [p["value"] for p in sleep["points"]] == [None] * 5 + [8.5, 7.5]
    assert (sleep["how"], sleep["value"], sleep["previous"], sleep["unit"]) == ("average", 8.0, None, "h")


def test_the_period_is_compared_with_the_one_before(client: TestClient) -> None:
    for days, steps in ((0, 4000), (1, 6000), (7, 2000), (13, 4000), (14, 90000)):
        sample(client, steps, days, "activity", "steps")
    steps_series = series(client, "activity")["steps"]
    assert (steps_series["value"], steps_series["previous"]) == (5000, 3000)


def test_weight_shows_the_latest_reading(client: TestClient) -> None:
    sample(client, 81, 5, "body", "weight")
    sample(client, 80, 2, "body", "weight")
    weight = series(client, "body")["weight"]
    assert (weight["how"], weight["value"]) == ("latest", 80)


def test_samples_that_make_no_sense_are_refused_whole(client: TestClient, db_session: Session) -> None:
    assert sample(client, 30).status_code == 400  # hours of sleep in a day
    assert sample(client, 1, name="dreams").status_code == 400
    assert sample(client, 1, area="github", name="contributions").status_code == 400  # hers to collect, not his to send
    assert sample(client, 7, days=-1).status_code == 400
    assert sample(client, 7, days=500).status_code == 400
    assert client.post("/api/v1/metrics/log", json={"samples": []}).status_code == 422
    mixed = [{"area": "sleep", "name": "hours", "value": v} for v in (7, 99)]
    assert client.post("/api/v1/metrics/log", json={"samples": mixed}).status_code == 400
    assert db_session.execute(select(Metrics.id)).all() == []


def test_habits_and_her_own_usage_are_counted_live(client: TestClient, db_session: Session) -> None:
    habit = client.post("/api/v1/habits/create", json={"name": "Read", "frequency": "daily"}).json()["id"]
    for days in (0, 1):
        client.post("/api/v1/habits/log", json={"habit_id": habit, "day": ago(days)})
    client.post("/api/v1/habits/log", json={"habit_id": habit, "day": ago(2), "status": "missed"})
    convo = db_session.execute(
        insert(Conversations).values(channel="web", started_at=NOW).returning(Conversations.id)
    ).scalar_one()
    late = datetime.combine(TODAY - timedelta(days=1), time(23, 30), ZONE)
    for role, at, latency in (("user", late, None), ("assistant", late, 2000), ("user", NOW, None)):
        db_session.execute(
            insert(Messages).values(conversation_id=convo, role=role, content="x", created_at=at, latency_ms=latency)
        )
    done = series(client, "habits")["done"]
    assert (done["value"], [p["value"] for p in done["points"]][-4:]) == (2, [0, 0, 1, 1])
    usage = series(client, "thea")
    assert [p["value"] for p in usage["messages"]["points"]][-2:] == [1, 1]
    assert usage["reply_seconds"]["value"] == 2


def test_summary_only_lists_what_has_data(client: TestClient) -> None:
    assert client.get("/api/v1/stats/summary").json() == {"range_days": 7, "items": []}
    sample(client, 7)
    sample(client, 6000, 40, "activity", "steps")
    week = client.get("/api/v1/stats/summary?range=7d").json()["items"]
    assert [(i["area"], i["name"], i["label"]) for i in week] == [("sleep", "hours", "Sleep")]
    assert len(week[0]["points"]) == 7
    assert len(client.get("/api/v1/stats/summary?range=90d").json()["items"]) == 2


@pytest.mark.parametrize("bad", ["area=sleep&range=0d", "area=sleep&range=9999d", "area=sleep&range=week", "area=nope"])
def test_bad_ranges_and_areas(client: TestClient, bad: str) -> None:
    assert client.get(f"/api/v1/stats/series?{bad}").status_code == 422


async def test_she_reads_the_same_numbers_as_the_dashboard(
    client: TestClient, db_session_factory: sessionmaker[Session]
) -> None:
    for days, hours in ((0, 6.5), (1, 8), (8, 5)):
        sample(client, hours, days)
    shown = series(client, "sleep")["hours"]
    tool = stats_tool(StatsBook(db_session_factory))
    ctx = ToolContext(session_id=1, now=datetime.now(UTC), timezone=ZONE.key, location=None)
    said = await tool.handler({"area": "sleep"}, ctx)
    assert f"Sleep: average {shown['value']:g} h" in said and "5 h the 7 days before" in said
    assert f"{ago(0)}: 6.5" in said and "2 of 7 days have data" in said
    assert "Sleep" in await tool.handler({}, ctx)
    assert "Nothing" in await tool.handler({"area": "activity"}, ctx)
    assert not tool.writes


def switch_on(db_session: Session, tool: str, integration: str) -> None:
    iid = db_session.execute(
        insert(Integrations).values(name=integration, enabled=True, status="connected").returning(Integrations.id)
    ).scalar_one()
    db_session.execute(insert(Tools).values(name=tool, enabled=True, integration_id=iid))


async def test_github_activity_is_collected_per_day(
    client: TestClient, db_session: Session, db_session_factory: sessionmaker[Session]
) -> None:
    days = [{"date": ago(1), "contributionCount": 4}, {"date": ago(0), "contributionCount": 0}]
    calendar = {"contributionCalendar": {"weeks": [{"contributionDays": days}]}}
    service = FakeService({"POST /graphql": {"data": {"viewer": {"contributionsCollection": calendar}}}})
    collector = GitHubActivity(GitHub("t", service.http), db_session_factory)
    await collector.run(NOW)
    assert service.seen == []  # switched off: GitHub isn't even asked
    switch_on(db_session, "github_manage", "github")
    await collector.run(NOW)
    await collector.run(NOW)
    points = series(client, "github")["contributions"]["points"]
    assert [p["value"] for p in points][-2:] == [4, 0]
    assert len(db_session.execute(select(Metrics.id)).all()) == 2

    db_session.execute(update(Config).values(privacy_mode=True))
    asked = len(service.seen)
    await collector.run(NOW)
    assert len(service.seen) == asked


def watch(*, broken: str = "") -> FakeService:
    claims = base64.urlsafe_b64encode(json.dumps({"exp": NOW.timestamp() + 86400}).encode()).decode()
    summary = {
        "calendarDate": ago(0),
        "movement": {"steps": {"value": 9100}},
        "heartRate": {"restingValue": 51},
        "intensityMinutes": {"moderate": 20, "vigorous": 15},
    }
    unworn = {"calendarDate": ago(1), "movement": {"steps": {"value": 0}}}
    run = {"startTimeLocal": f"{ago(0)} 07:00:00", "activityType": {"typeKey": "running"}, "distance": 1609.344}
    answers: dict[str, Any] = {
        "POST /personalapitoken-service/personal-api/personal-api-key/token": f"h.{claims}.s",
        "GET /usersummary-service/v2/dailysummaries": {"data": [unworn, summary]},
        "GET /sleep-service/sleep/dailySleepSummariesByDate": [{"calendarDate": ago(0), "sleepTimeSeconds": 27000}],
        "GET /activitylist-service/activities/search/activities": [run, run],
    }
    for first in (30, 6):
        path = f"GET /metrics-service/metrics/maxmet/daily/{ago(first)}/{ago(0)}"
        answers[path] = [{"generic": {"calendarDate": ago(0), "vo2MaxValue": 51}}]
    return FakeService({path: answer for path, answer in answers.items() if not (broken and broken in path)})


async def test_the_watch_fills_in_steps_sleep_heart_rate_and_running(
    client: TestClient, db_session: Session, db_session_factory: sessionmaker[Session]
) -> None:
    service = watch()
    collector = GarminNumbers(Garmin("k", service.http), db_session_factory)
    await collector.run(NOW)
    assert service.seen == []  # switched off: Garmin isn't even asked
    switch_on(db_session, "garmin_health", "garmin")
    await collector.run(NOW)
    activity = series(client, "activity")
    assert [p["value"] for p in activity["steps"]["points"]][-2:] == [None, 9100]  # not worn: a gap, not 0 steps
    assert activity["exercise_minutes"]["value"] == 35 and activity["running_miles"]["value"] == 2
    assert series(client, "sleep")["hours"]["value"] == 7.5
    body = series(client, "body")
    assert body["resting_heart_rate"]["value"] == 51 and body["vo2_max"]["value"] == 51


async def test_a_day_with_a_pulse_but_no_steps_yet_still_counts(
    client: TestClient, db_session: Session, db_session_factory: sessionmaker[Session]
) -> None:
    switch_on(db_session, "garmin_health", "garmin")
    service = watch()
    early = {
        "calendarDate": ago(0),
        "movement": {"steps": {"goal": 8000}},
        "heartRate": {"restingValue": 51},
        "intensityMinutes": {"moderate": 0, "vigorous": 0},
    }
    service.answers["GET /usersummary-service/v2/dailysummaries"] = {"data": [early]}
    await GarminNumbers(Garmin("k", service.http), db_session_factory).run(NOW)
    assert series(client, "body")["resting_heart_rate"]["value"] == 51
    activity = series(client, "activity")
    assert activity["exercise_minutes"]["value"] == 0 and "steps" not in activity


async def test_the_watch_is_read_hourly_a_month_back_the_first_time(
    client: TestClient, db_session: Session, db_session_factory: sessionmaker[Session]
) -> None:
    switch_on(db_session, "garmin_health", "garmin")
    service = watch()
    collector = GarminNumbers(Garmin("k", service.http), db_session_factory)
    await collector.run(NOW)
    first = len(service.seen)
    await collector.run(NOW + timedelta(minutes=15))
    assert len(service.seen) == first
    await collector.run(NOW + timedelta(hours=1))
    begins = [r.url.params["startDate"] for r in service.seen if r.url.path.endswith("dailysummaries")]
    assert begins == [ago(30), ago(6)]


async def test_one_watch_number_missing_doesnt_lose_the_others(
    client: TestClient, db_session: Session, db_session_factory: sessionmaker[Session]
) -> None:
    switch_on(db_session, "garmin_health", "garmin")
    await GarminNumbers(Garmin("k", watch(broken="maxmet").http), db_session_factory).run(NOW)
    assert series(client, "activity")["steps"]["value"] == 9100 and "vo2_max" not in series(client, "body")


async def test_meeting_hours_count_each_minute_once(
    client: TestClient, db_session: Session, db_session_factory: sessionmaker[Session]
) -> None:
    def event(day: int, start: str, end: str, **more: Any) -> dict[str, Any]:
        at = [datetime.combine(date.fromisoformat(ago(day)), time.fromisoformat(t), ZONE) for t in (start, end)]
        return {
            "summary": "x",
            "start": {"dateTime": at[0].isoformat()},
            "end": {"dateTime": at[1].isoformat()},
            **more,
        }

    declined = [{"self": True, "responseStatus": "declined"}]
    items = [
        event(1, "09:00", "10:00"),
        event(1, "09:30", "11:00"),  # overlaps the first: two hours in all
        event(1, "13:00", "15:00", attendees=declined),
        {"summary": "Trip", "start": {"date": ago(1)}, "end": {"date": ago(0)}},
        event(0, "09:00", "09:30"),
    ]
    switch_on(db_session, "calendar_manage", "google_calendar")
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"items": items})))
    await CalendarLoad(GoogleCalendar(Tokens(), http), db_session_factory).run(NOW)
    points = series(client, "calendar")["scheduled_hours"]["points"]
    assert [p["value"] for p in points][-3:] == [0, 2, 0.5]


def life(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post("/api/v1/life/list", json=body)
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()
    return found


def at(days: int, hour: int) -> datetime:
    return datetime.combine(TODAY - timedelta(days=days), time(hour), ZONE)


def remember(db_session: Session, content: str, days: int, salience: int, source: str, status: str = "active") -> None:
    db_session.execute(
        insert(Memories).values(
            content=content, occurred_at=at(days, 15), created_at=NOW, salience=salience, source=source, status=status
        )
    )


def test_a_day_in_the_life_log_is_what_he_did(client: TestClient, db_session: Session) -> None:
    task = {"source": "zach", "created_at": at(9, 9), "important": False}
    done = {"done_on": TODAY - timedelta(days=1), "closed_at": at(1, 10)}
    ids = [
        db_session.execute(insert(Tasks).values(title=title, **task, **more).returning(Tasks.id)).scalar_one()
        for title, more in (("Write the intro", done), ("Later", {}), ("Dropped", {"closed_at": at(1, 11)}))
    ]
    db_session.execute(
        insert(FocusSessions).values(task_ids=ids[:2], started_at=at(1, 8), ended_at=at(1, 9), hardcore=False)
    )
    db_session.execute(
        insert(FocusSessions).values(
            task_ids=ids[:1], started_at=at(1, 11), ended_at=at(1, 11) + timedelta(seconds=20), hardcore=False
        )
    )
    habit = client.post("/api/v1/habits/create", json={"name": "Read", "frequency": "daily"}).json()["id"]
    client.post("/api/v1/habits/log", json={"habit_id": habit, "day": ago(1)})
    client.post("/api/v1/habits/log", json={"habit_id": habit, "day": ago(2), "status": "missed"})
    for summary, private in (("Planned the trip.", False), ("Secret.", True), (None, False)):
        db_session.execute(
            insert(Conversations).values(channel="web", started_at=at(1, 20), summary=summary, private=private)
        )
    sample(client, 7.5, 1)
    sample(client, 0, 1, "activity", "exercise_minutes")

    page = life(client)
    assert [d["day"] for d in page["items"]] == [ago(1)] and (page["total"], page["has_more"]) == (1, False)
    [day] = page["items"]
    assert [(m["kind"], m["text"], m["minutes"]) for m in day["moments"]] == [
        ("focus", "Write the intro, Later", 60),
        ("task", "Write the intro", None),
        ("talk", "Planned the trip.", None),
        ("habit", "Read", None),
    ]
    assert day["moments"][2]["conversation_id"] is not None
    assert day["numbers"] == [{"name": "hours", "label": "Sleep", "unit": "h", "value": 7.5}]


def test_the_life_log_keeps_what_happened_and_leaves_what_she_knows_to_memory(
    client: TestClient, db_session: Session
) -> None:
    remember(db_session, "Moved house", 30, 5, "conversation:12")
    remember(db_session, "Likes tea", 2, 4, "conversation:1")
    remember(db_session, "Merged a fix", 1, 2, "integration:github")
    remember(db_session, "Old news", 1, 5, "conversation:1", "forgotten")
    moments = [m for d in life(client)["items"] for m in d["moments"]]
    assert [(m["kind"], m["text"], m["conversation_id"]) for m in moments] == [
        ("github", "Merged a fix", None),
        ("memory", "Moved house", 12),
    ]


def test_the_life_log_pages_by_day_and_searches_what_happened(client: TestClient, db_session: Session) -> None:
    for days, text in ((1, "Saw 100% of it"), (1, "Merged a fix"), (3, "Merged another"), (5, "Rested")):
        remember(db_session, text, days, 5, "conversation:1")
    sample(client, 8, 2)  # a day of numbers alone is a day too
    first = life(client, limit=2)
    assert [d["day"] for d in first["items"]] == [ago(1), ago(2)] and (first["total"], first["has_more"]) == (4, True)
    assert [d["day"] for d in life(client, limit=2, offset=2)["items"]] == [ago(3), ago(5)]
    found = life(client, search="MERGED")
    assert [(d["day"], [m["text"] for m in d["moments"]]) for d in found["items"]] == [
        (ago(1), ["Merged a fix"]),
        (ago(3), ["Merged another"]),
    ]
    assert life(client, search="100%")["total"] == 1 and life(client, search="%")["total"] == 1


def test_sharing_a_link_remembers_it_unless_privacy_mode_is_on(client: TestClient, db_session: Session) -> None:
    link = {"kind": "link", "content": "https://example.com/a", "title": "A good read"}
    saved = client.post("/api/v1/phone/share", json=link)
    assert (saved.status_code, saved.json()) == (200, {"remembered": True})
    row = db_session.execute(select(Memories.content, Memories.source, Memories.salience)).one()
    assert tuple(row) == ("Saved a link: A good read https://example.com/a", "phone:share", 3)
    assert client.post("/api/v1/life/list", json={}).json()["items"][0]["moments"][0]["kind"] == "phone"
    assert client.post("/api/v1/phone/share", json={"kind": "link", "content": "javascript:x"}).status_code == 422
    assert client.post("/api/v1/phone/share", json={"kind": "note", "content": "a" * 401}).status_code == 422
    db_session.execute(update(Config).values(privacy_mode=True))
    refused = client.post("/api/v1/phone/share", json={"kind": "note", "content": "hidden"})
    assert refused.status_code == 409 and "Privacy mode" in refused.json()["detail"]
    assert len(db_session.execute(select(Memories.id)).all()) == 1


def test_how_the_computer_is_doing(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stats, "read_machine", lambda: Machine(12.0, 8.0, 32.0, [Disk("D:", 100.0, 500.0)]))
    assert client.get("/api/v1/machine").json() == {
        "cpu": 12.0,
        "memory_used": 8.0,
        "memory": 32.0,
        "disks": [{"name": "D:", "free": 100.0, "size": 500.0}],
    }
