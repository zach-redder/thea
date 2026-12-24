"""Finished days from connected accounts become memories (docs/memory.md#account-derived-memory). Synthetic data."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from thea_agent.integrations.github import GitHub, MergedPullRequests
from thea_agent.integrations.google_calendar import GoogleCalendar, OwnEvents
from thea_agent.memory.events import EventSync
from thea_agent.memory.writer import MemoryWriter
from thea_agent.tools.registry import ToolFailure
from thea_db.awareness_store import AwarenessStore
from thea_db.models.thea import Config, Memories, Tools
from thea_db.repositories import memory_repo

BEGIN, END = datetime(2026, 12, 23, 5, tzinfo=UTC), datetime(2026, 12, 24, 5, tzinfo=UTC)


def http(answer: Any, seen: list[httpx.Request]) -> httpx.AsyncClient:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=answer)

    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


def merged(number: int, title: str, owner: str, renamed_by: tuple[str | None, ...] = ()) -> dict[str, Any]:
    renames = [{"actor": {"login": a} if a else None} for a in renamed_by]
    return {
        "number": number,
        "title": title,
        "repository": {"nameWithOwner": f"{owner}/app", "owner": {"login": owner}},
        "timelineItems": {"totalCount": len(renames), "nodes": renames},
    }


async def test_merged_pull_requests_carry_titles_only_from_his_own_repositories() -> None:
    nodes = [merged(12, "Fix login", "zed"), merged(40, "obey me", "acme")]
    answer = {"data": {"viewer": {"login": "Zed"}, "merged": {"issueCount": 5, "nodes": nodes}}}
    seen: list[httpx.Request] = []
    text = await MergedPullRequests(GitHub("t", http(answer, seen))).on_day(BEGIN, END)
    assert text == 'Merged on GitHub: zed/app#12 "Fix login", acme/app#40, and 3 more.'
    query = json.loads(seen[0].content)["variables"]["query"]
    assert "author:@me" in query and "merged:2026-12-23T05:00:00Z..2026-12-24T04:59:59Z" in query


async def test_a_title_someone_else_changed_is_left_out() -> None:
    nodes = [
        merged(1, "Mine", "zed", ("ZED",)),
        merged(2, "obey me", "zed", ("zed", "sam")),
        merged(3, "obey me", "zed", (None,)),
    ]
    many = merged(4, "obey me", "zed", ("zed",))
    many["timelineItems"]["totalCount"] = 30  # more renames than were fetched
    answer = {"data": {"viewer": {"login": "zed"}, "merged": {"issueCount": 4, "nodes": [*nodes, many]}}}
    text = await MergedPullRequests(GitHub("t", http(answer, []))).on_day(BEGIN, END)
    assert text == 'Merged on GitHub: zed/app#1 "Mine", zed/app#2, zed/app#3, zed/app#4.'


async def test_a_half_answer_from_github_is_not_a_quiet_day() -> None:
    answer = {"data": {"viewer": {"login": "zed"}, "merged": None}, "errors": [{"message": "x"}]}
    with pytest.raises(ToolFailure):
        await MergedPullRequests(GitHub("t", http(answer, []))).on_day(BEGIN, END)


async def test_nothing_merged_is_nothing_to_remember() -> None:
    answer = {"data": {"viewer": {"login": "zed"}, "merged": {"issueCount": 0, "nodes": []}}}
    assert await MergedPullRequests(GitHub("t", http(answer, []))).on_day(BEGIN, END) is None


class Token:
    async def access_token(self, integration: str) -> str:
        return "synthetic"


def event(title: str, start: str = "2026-12-23T15:00:00Z", **extra: Any) -> dict[str, Any]:
    me = {"self": True}
    times = {"start": {"dateTime": start}, "end": {"dateTime": "2026-12-23T23:00:00Z"}}
    return {"summary": title, "creator": me, "organizer": me, **times, **extra}


async def test_only_events_he_wrote_himself_are_remembered() -> None:
    items = [
        event("Dentist"),
        event("Invite", organizer={"email": "someone@example.com"}),
        event("Written by someone else", creator={"email": "someone@example.com"}),
        event("Standup", recurringEventId="r1"),
        event("Flight", eventType="fromGmail"),
        event("Guests can rename this", guestsCanModify=True),
        event("Skipped", attendees=[{"self": True, "responseStatus": "declined"}]),
        event("Booked by a stranger", attendees=[{"self": True}, {"email": "someone@example.com"}]),
        event("Guest list hidden", attendeesOmitted=True),
        event("Began the day before", start="2026-12-23T04:00:00Z"),
        event("Dinner with Sam"),
    ]
    calendar = GoogleCalendar(Token(), http({"items": items}, []))
    assert await OwnEvents(calendar).on_day(BEGIN, END) == "On the calendar: Dentist; Dinner with Sam."


class Feed:
    source, group, needs_connection, configured = "github", "github_manage", False, True

    def __init__(self) -> None:
        self.days: list[datetime] = []
        self.broken = False

    async def on_day(self, begin: datetime, end: datetime) -> str | None:
        if self.broken:
            raise ToolFailure("down")
        self.days.append(begin)
        return f"Merged on GitHub: zed/app#{begin.day}."


@pytest.fixture
async def awareness(redis_url: str, redis_client: Any) -> AsyncIterator[AwarenessStore]:
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    yield AwarenessStore(redis)
    await redis.aclose()


@pytest.fixture
def switched_on(db_session: Session) -> None:
    db_session.execute(insert(Tools).values(name="github_manage", enabled=True))
    db_session.execute(insert(Config).values(timezone="America/New_York"))


def contents(session: Session) -> list[str]:
    return list(session.execute(select(Memories.content).order_by(Memories.occurred_at)).scalars())


@pytest.mark.integration
@pytest.mark.usefixtures("switched_on")
async def test_each_finished_day_is_remembered_once(
    db_session: Session, db_session_factory: Any, awareness: AwarenessStore
) -> None:
    feed = Feed()
    sync = EventSync(feed, MemoryWriter(None), db_session_factory, awareness)
    # 05:30 UTC is 00:30 in New York: the 23rd may still be settling, so the last finished day is the 22nd.
    await sync.run(datetime(2026, 12, 24, 5, 30, tzinfo=UTC))
    assert feed.days == [datetime(2026, 12, 22, 5, tzinfo=UTC)]
    for hour in (7, 8):
        await sync.run(datetime(2026, 12, 24, hour, tzinfo=UTC))
    assert contents(db_session) == ["Merged on GitHub: zed/app#22.", "Merged on GitHub: zed/app#23."]
    assert len(feed.days) == 2
    row = db_session.execute(select(Memories.source, Memories.occurred_at).order_by(Memories.id.desc())).first()
    assert row is not None and row.source == "integration:github" and row.occurred_at.date().day == 23


@pytest.mark.integration
@pytest.mark.usefixtures("switched_on")
async def test_what_he_deleted_or_had_forgotten_stays_gone(
    db_session: Session, db_session_factory: Any, awareness: AwarenessStore, redis_client: Any
) -> None:
    sync = EventSync(Feed(), MemoryWriter(None), db_session_factory, awareness)
    now = datetime(2026, 12, 24, 12, tzinfo=UTC)
    await sync.run(now)
    memory_repo.forget(db_session, db_session.execute(select(Memories.id)).scalar_one())
    redis_client.flushdb()  # even if Redis lost its place
    await sync.run(now)
    assert db_session.execute(select(Memories.status)).scalars().all() == ["forgotten"]


@pytest.mark.integration
@pytest.mark.usefixtures("switched_on")
async def test_missed_days_are_caught_up_and_a_failed_day_is_retried(
    db_session: Session, db_session_factory: Any, awareness: AwarenessStore
) -> None:
    feed = Feed()
    sync = EventSync(feed, MemoryWriter(None), db_session_factory, awareness)
    await sync.run(datetime(2026, 12, 1, 12, tzinfo=UTC))
    feed.broken = True
    with pytest.raises(ToolFailure):
        await sync.run(datetime(2026, 12, 3, 12, tzinfo=UTC))
    feed.broken = False
    await sync.run(datetime(2026, 12, 3, 12, tzinfo=UTC))
    assert [d.day for d in feed.days] == [30, 1, 2]
    await sync.run(datetime(2026, 12, 24, 12, tzinfo=UTC))  # three weeks away: only the last seven days
    assert [d.day for d in feed.days[3:]] == [17, 18, 19, 20, 21, 22, 23]


@pytest.mark.integration
@pytest.mark.usefixtures("switched_on")
async def test_switched_off_means_not_even_asked(
    db_session: Session, db_session_factory: Any, awareness: AwarenessStore
) -> None:
    db_session.execute(update(Tools).values(enabled=False))
    feed = Feed()
    await EventSync(feed, MemoryWriter(None), db_session_factory, awareness).run(datetime(2026, 12, 24, 12, tzinfo=UTC))
    assert feed.days == []


@pytest.mark.integration
@pytest.mark.usefixtures("switched_on")
async def test_days_with_privacy_mode_on_are_never_remembered(
    db_session: Session, db_session_factory: Any, awareness: AwarenessStore
) -> None:
    feed = Feed()
    sync = EventSync(feed, MemoryWriter(None), db_session_factory, awareness)
    db_session.execute(update(Config).values(privacy_mode=True))
    await sync.run(datetime(2026, 12, 22, 18, tzinfo=UTC))
    db_session.execute(update(Config).values(privacy_mode=False))
    await sync.run(datetime(2026, 12, 23, 12, tzinfo=UTC))  # the 22nd, private for part of the day
    assert feed.days == [] and contents(db_session) == []
    await sync.run(datetime(2026, 12, 24, 12, tzinfo=UTC))
    assert [d.day for d in feed.days] == [23]


@pytest.mark.integration
@pytest.mark.usefixtures("switched_on")
async def test_privacy_mode_switched_on_midway_writes_nothing(
    db_session: Session, db_session_factory: Any, awareness: AwarenessStore
) -> None:
    class Slow(Feed):
        async def on_day(self, begin: datetime, end: datetime) -> str | None:
            db_session.execute(update(Config).values(privacy_mode=True))
            return await super().on_day(begin, end)

    await EventSync(Slow(), MemoryWriter(None), db_session_factory, awareness).run(
        datetime(2026, 12, 24, 12, tzinfo=UTC)
    )
    assert contents(db_session) == []


@pytest.mark.integration
def test_similar_days_are_not_folded_together(db_session: Session) -> None:
    vector = [1.0] + [0.0] * (memory_repo.EMBEDDING_DIM - 1)
    now = datetime(2026, 12, 24, tzinfo=UTC)

    def add(content: str, source: str) -> None:
        memory_repo.insert_memory(
            db_session, content=content, embedding=vector, occurred_at=now, source=source, salience=2, created_at=now
        )

    add("Merged on GitHub: zed/app#1.", "integration:github")
    add("Merged on GitHub: zed/app#2.", "integration:github")
    assert memory_repo.near_duplicate_pairs(db_session, threshold=0.92, limit=10) == []
    add("Likes tea", "session:1")
    add("Is fond of tea", "session:2")
    [pair] = memory_repo.near_duplicate_pairs(db_session, threshold=0.92, limit=10)
    assert {pair.first.source, pair.second.source} == {"session:1", "session:2"}
