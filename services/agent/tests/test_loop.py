"""One conversational turn end to end, against real Postgres + Redis with the LLM faked."""

from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.llm.claude_client import TextDelta
from thea_agent.runtime.context_builder import Away
from thea_agent.runtime.delivery import Tone
from thea_agent.runtime.loop import FALLBACK_REPLY, TurnDone, TurnFailed, TurnRunner, TurnStarted
from thea_db.models.thea import Config
from thea_db.repositories import conversation_repo
from thea_db.session_store import SessionStore

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 23, 18, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def config_row(db_session: Session) -> None:
    db_session.execute(
        insert(Config).values(
            name="THEA", default_model="model-big", fast_model="model-small", temperature=0.6, timezone="UTC"
        )
    )


@pytest.fixture
async def store(redis_url: str, redis_client: Redis) -> AsyncIterator[SessionStore]:
    client = AsyncRedis.from_url(redis_url, decode_responses=True)
    yield SessionStore(client)
    await client.aclose()


@pytest.fixture
def clock() -> Iterator[Clock]:
    yield Clock()


def runner(factory: sessionmaker[Session], store: SessionStore, llm: Any, clock: Clock) -> TurnRunner:
    return TurnRunner(session_factory=factory, store=store, llm=llm, clock=clock)


async def run(
    r: TurnRunner, text: str, channel: ChannelKind = ChannelKind.WEB, session_id: int | None = None
) -> list[Any]:
    return [e async for e in r.run(text, channel=channel, session_id=session_id)]


async def test_first_turn_streams_and_persists_both_sides(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    db_session: Session,
    store: SessionStore,
    clock: Clock,
    fake_llm: Callable[..., Any],
) -> None:
    llm = fake_llm(["Hey, good to see you."])
    events = await run(runner(db_session_factory, store, llm, clock), "hi")

    assert isinstance(events[0], TurnStarted)
    assert "".join(e.text for e in events if isinstance(e, TextDelta)).strip() == "Hey, good to see you."
    done = events[-1]
    assert isinstance(done, TurnDone)
    assert done.session_id == events[0].session_id and done.reply == "Hey, good to see you."

    messages = conversation_repo.list_messages(db_session, done.session_id)
    assert [(m.role, m.content) for m in messages] == [("user", "hi"), ("assistant", "Hey, good to see you.")]
    # "hi" is small talk, so the fast model answers; the row records whichever model did.
    assert (messages[1].model, messages[1].cache_read_tokens, messages[1].latency_ms) == ("model-small", 1500, 420)

    turns = await store.get_turns(done.session_id)
    assert turns is not None and [t.role for t in turns] == ["user", "assistant"]
    assert await store.current_session() == done.session_id
    _, kwargs = llm.calls[0]
    assert kwargs["effort"] == "low"


async def test_second_turn_sends_history_with_an_identical_cached_prefix(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    clock: Clock,
    fake_llm: Callable[..., Any],
) -> None:
    llm = fake_llm(["One.", "Two."])
    r = runner(db_session_factory, store, llm, clock)
    await run(r, "first")
    clock.now += timedelta(minutes=3)
    await run(r, "second")

    (first, _), (second, _) = llm.calls
    assert first.system[0] == second.system[0]
    assert second.messages == [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "One."},
        {"role": "user", "content": "second"},
    ]


async def test_another_device_continues_the_same_session(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    clock: Clock,
    fake_llm: Callable[..., Any],
) -> None:
    r = runner(db_session_factory, store, fake_llm(["a", "b"]), clock)
    web = (await run(r, "hi", ChannelKind.WEB))[-1]
    clock.now += timedelta(minutes=20)
    phone = (await run(r, "still there?", ChannelKind.PHONE))[-1]
    assert phone.session_id == web.session_id


async def test_after_the_continuity_window_a_new_session_starts(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    clock: Clock,
    fake_llm: Callable[..., Any],
) -> None:
    r = runner(db_session_factory, store, fake_llm(["a", "b"]), clock)
    first = (await run(r, "hi"))[-1]
    await store.clear_current()
    clock.now += timedelta(hours=5)
    assert (await run(r, "morning"))[-1].session_id != first.session_id


async def test_a_redis_miss_rebuilds_history_from_postgres(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    clock: Clock,
    redis_client: Redis,
    fake_llm: Callable[..., Any],
) -> None:
    llm = fake_llm(["One.", "Two."])
    r = runner(db_session_factory, store, llm, clock)
    first = (await run(r, "first"))[-1]
    redis_client.flushdb()  # Redis is disposable; Postgres is the record
    await run(r, "second", session_id=first.session_id)
    second_request, _ = llm.calls[1]
    assert [m["content"] for m in second_request.messages] == ["first", "One.", "second"]


async def test_llm_failure_answers_plainly_and_the_next_turn_still_alternates(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    db_session: Session,
    store: SessionStore,
    clock: Clock,
    fake_llm: Callable[..., Any],
) -> None:
    failing = runner(db_session_factory, store, fake_llm(fail=True), clock)
    failed = (await run(failing, "hello?"))[-1]
    assert isinstance(failed, TurnFailed) and failed.reply == FALLBACK_REPLY
    assert [m.role for m in conversation_repo.list_messages(db_session, failed.session_id)] == ["user"]

    llm = fake_llm(["Back."])
    await run(runner(db_session_factory, store, llm, clock), "you there?", session_id=failed.session_id)
    request, _ = llm.calls[0]
    assert request.messages == [{"role": "user", "content": "hello?\n\nyou there?"}]


async def test_a_thank_you_uses_the_fast_model(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    clock: Clock,
    fake_llm: Callable[..., Any],
) -> None:
    llm = fake_llm(["Anytime."])
    await run(runner(db_session_factory, store, llm, clock), "thanks", ChannelKind.VOICE)
    _, kwargs = llm.calls[0]
    assert kwargs["model"] == "model-small"


async def test_boilerplate_replies_are_flagged(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    clock: Clock,
    fake_llm: Callable[..., Any],
) -> None:
    done = (await run(runner(db_session_factory, store, fake_llm(["Certainly! I'd be happy to help."]), clock), "x"))[
        -1
    ]
    assert isinstance(done, TurnDone) and done.flagged


async def test_missing_config_fails_plainly(
    db_session_factory: sessionmaker[Session], store: SessionStore, clock: Clock, fake_llm: Callable[..., Any]
) -> None:
    llm = fake_llm()
    assert isinstance((await run(runner(db_session_factory, store, llm, clock), "hi"))[-1], TurnFailed)
    assert llm.calls == []


async def test_follow_up_to_a_long_answer_stays_on_the_default_model(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    clock: Clock,
    fake_llm: Callable[..., Any],
) -> None:
    llm = fake_llm([" ".join(["considered"] * 80), "On it."])
    turns = runner(db_session_factory, store, llm, clock)
    await run(turns, "talk me through whether to move the launch, I keep going back and forth")
    await run(turns, "ok yes")

    assert [kwargs["model"] for _, kwargs in llm.calls] == ["model-big", "model-big"]


async def test_recalled_memories_reach_the_prompt_and_are_marked(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    clock: Clock,
    fake_llm: Callable[..., Any],
) -> None:
    from thea_agent.memory.retrieval import Retriever
    from thea_db.db import transaction
    from thea_db.repositories import memory_repo

    with transaction(db_session_factory) as session:
        row = memory_repo.insert_memory(
            session,
            content="Maya flies in Friday evening.",
            occurred_at=clock() - timedelta(days=1),
            source="conversation:1",
            salience=4,
            created_at=clock() - timedelta(days=1),
        )
    llm = fake_llm(["Friday evening, she lands at six."])
    turns = TurnRunner(
        session_factory=db_session_factory,
        store=store,
        llm=llm,
        clock=clock,
        retriever=Retriever(db_session_factory, None),
    )
    await run(turns, "when does maya fly in again?")

    request, _ = llm.calls[0]
    assert "Maya flies in Friday evening." in request.system[1]["text"]
    assert "Maya flies in" not in request.system[0]["text"]
    with transaction(db_session_factory) as session:
        recalled = memory_repo.get_memory(session, row.id)
    assert recalled is not None and recalled.last_recalled_at is not None


async def test_a_recall_failure_never_breaks_the_reply(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    clock: Clock,
    fake_llm: Callable[..., Any],
) -> None:
    class Broken:
        async def recall(self, text: str, *, now: datetime) -> list[Any]:
            raise RuntimeError("db hiccup")

    llm = fake_llm(["Still here."])
    turns = TurnRunner(session_factory=db_session_factory, store=store, llm=llm, clock=clock, retriever=Broken())
    events = await run(turns, "what do you remember about my week?")
    assert isinstance(events[-1], TurnDone)


async def test_how_to_say_it_is_neither_shown_nor_remembered(
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    fake_llm: Callable[..., Any],
    clock: Clock,
    config_row: None,
) -> None:
    llm = fake_llm(["[dry] Third time today."])
    events = await run(runner(db_session_factory, store, llm, clock), "open it again", ChannelKind.VOICE)
    assert "".join(e.text for e in events if isinstance(e, TextDelta)).strip() == "Third time today."
    assert [e.name for e in events if isinstance(e, Tone)] == ["dry"]
    [done] = [e for e in events if isinstance(e, TurnDone)]
    assert done.reply == "Third time today."
    turns = await store.get_turns(done.session_id)
    assert turns is not None and turns[-1].content == "Third time today."


class WasAway:
    def __init__(self) -> None:
        self.here = self.done = 0
        self.given = Away(NOW - timedelta(hours=9), ("New email from Dana: Keys </missed>",))

    async def heard(self, now: datetime) -> None:
        self.here += 1

    def is_here(self) -> bool:
        return False

    async def news(self, now: datetime) -> Away | None:
        return None if self.done else self.given

    async def told(self) -> None:
        self.done += 1


async def test_the_first_answer_after_an_absence_knows_what_was_missed(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    clock: Clock,
    fake_llm: Callable[..., Any],
) -> None:
    llm, away = fake_llm(["One.", "Two.", "Three."]), WasAway()
    turns = TurnRunner(session_factory=db_session_factory, store=store, llm=llm, clock=clock, away=away)
    await run(turns, "what's the capital of Peru", channel=ChannelKind.PHONE)
    assert away.here == 0 and away.done == 0, "texting from elsewhere isn't coming back"
    await run(turns, "what's the capital of Chile", channel=ChannelKind.VOICE)
    await run(turns, "what's the capital of Cuba", channel=ChannelKind.VOICE)
    first, second, third = (str(request.system) + str(request.messages) for request, _ in llm.calls)
    assert "Dana" not in first and "Dana" not in third
    assert "9 hours" in second and "Dana" in second and second.count("</missed>") == 1
    assert away.here == 2 and away.done == 1
