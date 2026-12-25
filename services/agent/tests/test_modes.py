"""Modes and phrases inside a turn, and which jobs still run."""

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.runtime.loop import TurnDone, TurnRunner, TurnStarted
from thea_agent.runtime.modes import OFF_REPLY, REPLIES, mode_tool, wanted
from thea_agent.scheduler.proactive import REMINDER_JOB, SWEEP_JOB, build_scheduler
from thea_db.models.thea import Config
from thea_db.repositories import config_repo, conversation_repo, mode_repo, phrase_repo, tool_repo
from thea_db.session_store import SessionStore

NOW = datetime(2026, 12, 24, 18, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("said", "mode"),
    [
        ("Go to sleep.", "asleep"),
        ("hey Thea, go to sleep please", "asleep"),
        ("sleep mode", "asleep"),
        ("Wake up!", "active"),
        ("back to normal", "active"),
        ("turn off private mode", "active"),
        ("private mode off", "active"),
        ("Go private", "private"),
        ("switch to private mode", "private"),
        ("private mode", "private"),
        ("shut down", "off"),
        ("turn yourself off", "off"),
        ("turn to sleep mode", "asleep"),
        ("go into sleep mode", "asleep"),
        ("put yourself to sleep", "asleep"),
        ("switch yourself to private mode", "private"),
        ("go to off mode", "off"),
        ("off mode", "off"),
        ("set yourself to awake mode", "active"),
        ("turn on", None),
        ("turn off", None),
        ("what's private mode?", None),
        ("shut down my computer", None),
        ("wake me up at seven", None),
        ("remind me to go to sleep", None),
        ("good morning", None),
        ("", None),
    ],
)
def test_the_words_that_switch_her(said: str, mode: str | None) -> None:
    assert wanted(said) == mode


@pytest.mark.parametrize("said", ["Good morning", "I'm up", "wake up"])
def test_a_morning_greeting_wakes_her_only_when_she_is_asleep(said: str) -> None:
    assert wanted(said, now="asleep") == "active"


@pytest.fixture
def config_row(db_session: Session) -> None:
    db_session.execute(insert(Config).values(name="T", default_model="big", fast_model="small", timezone="UTC"))


@pytest.fixture
async def store(redis_url: str, redis_client: Redis) -> AsyncIterator[SessionStore]:
    client = AsyncRedis.from_url(redis_url, decode_responses=True)
    yield SessionStore(client)
    await client.aclose()


async def turn(r: TurnRunner, text: str, session_id: int | None = None) -> tuple[int, str]:
    events = [e async for e in r.run(text, channel=ChannelKind.WEB, session_id=session_id)]
    assert isinstance(events[0], TurnStarted) and isinstance(events[-1], TurnDone)
    return events[0].session_id, events[-1].reply


@pytest.mark.integration
async def test_switching_happens_without_the_model_and_private_talk_starts_afresh(
    config_row: None,
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    fake_llm: Callable[..., Any],
) -> None:
    llm = fake_llm(["Sure.", "Hm.", "Yes."])
    r = TurnRunner(session_factory=db_session_factory, store=store, llm=llm, clock=lambda: NOW)
    ordinary, _ = await turn(r, "How was my day?")
    sid, reply = await turn(r, "go private", ordinary)
    assert sid == ordinary and reply == REPLIES["private"] and len(llm.calls) == 1
    secret, _ = await turn(r, "Between us then.", ordinary)
    assert secret != ordinary
    kept, hidden = (conversation_repo.get_conversation(db_session, i) for i in (ordinary, secret))
    assert kept is not None and not kept.private and hidden is not None and hidden.private
    await turn(r, "back to normal", secret)
    again, _ = await turn(r, "Where were we?", secret)
    assert again == ordinary  # and nothing private comes along
    assert "Between us" not in str(llm.calls[-1][0].messages)


@pytest.mark.integration
def test_going_to_sleep_never_needs_a_yes(db_session_factory: sessionmaker[Session]) -> None:
    async def switched(mode: str, by: str) -> None: ...

    spec = mode_tool(db_session_factory, switched, lambda: NOW)
    herself = tool_repo.ToolGroup(1, spec.group, True, False, None)
    assert not spec.requires_confirm(herself, read_outside=True)


async def test_while_off_she_only_answers_to_being_switched_on(
    config_row: None,
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    fake_llm: Callable[..., Any],
) -> None:
    llm = fake_llm(["Hey."])
    r = TurnRunner(session_factory=db_session_factory, store=store, llm=llm, clock=lambda: NOW)
    await turn(r, "shut down")
    assert (await turn(r, "What's the weather?"))[1] == OFF_REPLY and llm.calls == []
    assert (await turn(r, "wake up"))[1] == REPLIES["active"]
    config = config_repo.get_config(db_session)
    assert config is not None and config.mode == "active"


@pytest.mark.integration
async def test_a_phrase_stands_for_its_request(
    config_row: None,
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    fake_llm: Callable[..., Any],
) -> None:
    phrase_repo.add(db_session, "Movie time", "dim the living room and play my film playlist", at=NOW)
    phrase_repo.add(db_session, "Lights out", "go to sleep", at=NOW)
    llm = fake_llm(["Done.", "Not yet."])
    r = TurnRunner(session_factory=db_session_factory, store=store, llm=llm, clock=lambda: NOW)
    sid, _ = await turn(r, "movie time!")
    assert "play my film playlist" in str(llm.calls[0][0].messages[-1]["content"])
    assert conversation_repo.list_messages(db_session, sid)[0].content == "movie time!"  # what was said
    await turn(r, "is it movie time yet?")
    assert "film playlist" not in str(llm.calls[1][0].messages[-1]["content"])
    assert (await turn(r, "lights out"))[1] == REPLIES["asleep"]


async def test_nothing_runs_in_the_background_while_she_is_off() -> None:
    ran: list[str] = []
    awake = False

    class Work:
        async def sweep(self, *, now: datetime) -> list[Any]:
            ran.append("sweep")
            return []

        async def run(self, *, now: datetime) -> None: ...

        async def fire(self, now: datetime) -> None:
            ran.append("fire")

    async def on() -> bool:
        return awake

    scheduler = build_scheduler(closer=Work(), nightly=Work(), timezone=None, reminders=Work(), on=on)
    for job in (SWEEP_JOB, REMINDER_JOB):
        await scheduler.get_job(job).func()
    assert ran == []
    awake = True
    for job in (SWEEP_JOB, REMINDER_JOB):
        await scheduler.get_job(job).func()
    assert ran == ["sweep", "fire"]


@pytest.mark.integration
async def test_a_day_with_a_private_stretch_never_becomes_a_memory(
    config_row: None, db_session: Session, db_session_factory: sessionmaker[Session], redis_client: Redis
) -> None:
    from thea_agent.memory.events import EventSync

    looked: list[datetime] = []

    class Feed:
        source, group, needs_connection, configured = "github", "github_manage", False, True

        async def on_day(self, begin: datetime, end: datetime) -> str | None:
            looked.append(begin)
            return None

    class Progress:
        async def remembered_through(self, source: str) -> Any:
            return (NOW - timedelta(days=3)).date()

        async def mark_remembered(self, source: str, day: Any) -> None: ...

    from thea_db.models.thea import Tools

    db_session.execute(insert(Tools).values(name="github_manage", enabled=True))
    mode_repo.switch(db_session, "private", at=NOW - timedelta(days=2), by="web")
    mode_repo.switch(db_session, "active", at=NOW - timedelta(days=2) + timedelta(minutes=5), by="web")
    await EventSync(Feed(), None, db_session_factory, Progress()).run(NOW)  # type: ignore[arg-type]
    assert [b.day for b in looked] == [23]  # not the 22nd
