"""One conversational turn end to end, against real Postgres + Redis with the LLM faked."""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.llm.claude_client import Done, LLMUnavailable, StreamEvent, TextDelta, Usage
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.runtime.loop import FALLBACK_REPLY, TurnDone, TurnFailed, TurnRunner, TurnStarted
from thea_db.models.thea import Config
from thea_db.repositories import conversation_repo
from thea_db.session_store import SessionStore

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 23, 18, 0, tzinfo=UTC)


class FakeLLM:
    def __init__(self, replies: list[str] | None = None, fail: bool = False) -> None:
        self.replies = list(replies or ["Hey."])
        self.fail = fail
        self.calls: list[tuple[ClaudeRequest, dict[str, Any]]] = []

    async def stream_reply(self, request: ClaudeRequest, **kwargs: Any) -> AsyncIterator[StreamEvent]:
        self.calls.append((request, kwargs))
        if self.fail:
            raise LLMUnavailable("APIConnectionError")
        text = self.replies.pop(0) if self.replies else "Okay."
        for word in text.split(" "):
            yield TextDelta(word + " ")
        yield Done(
            text=text,
            model=kwargs["model"],
            stop_reason="end_turn",
            usage=Usage(input_tokens=10, output_tokens=3, cache_read_tokens=1500, cache_write_tokens=0),
            latency_ms=420,
        )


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


def runner(factory: sessionmaker[Session], store: SessionStore, llm: FakeLLM, clock: Clock) -> TurnRunner:
    return TurnRunner(session_factory=factory, store=store, llm=llm, clock=clock)


async def run(
    r: TurnRunner, text: str, channel: ChannelKind = ChannelKind.WEB, session_id: int | None = None
) -> list[Any]:
    return [e async for e in r.run(text, channel=channel, session_id=session_id)]


async def test_first_turn_streams_and_persists_both_sides(
    config_row: None, db_session_factory: sessionmaker[Session], db_session: Session, store: SessionStore, clock: Clock
) -> None:
    llm = FakeLLM(["Hey, good to see you."])
    events = await run(runner(db_session_factory, store, llm, clock), "hi")

    assert isinstance(events[0], TurnStarted)
    assert "".join(e.text for e in events if isinstance(e, TextDelta)).strip() == "Hey, good to see you."
    done = events[-1]
    assert isinstance(done, TurnDone)
    assert done.session_id == events[0].session_id and done.reply == "Hey, good to see you."

    messages = conversation_repo.list_messages(db_session, done.session_id)
    assert [(m.role, m.content) for m in messages] == [("user", "hi"), ("assistant", "Hey, good to see you.")]
    assert (messages[1].model, messages[1].cache_read_tokens, messages[1].latency_ms) == ("model-big", 1500, 420)

    turns = await store.get_turns(done.session_id)
    assert turns is not None and [t.role for t in turns] == ["user", "assistant"]
    assert await store.current_session() == done.session_id
    _, kwargs = llm.calls[0]
    assert kwargs["temperature"] == pytest.approx(0.6)


async def test_second_turn_sends_history_with_an_identical_cached_prefix(
    config_row: None, db_session_factory: sessionmaker[Session], store: SessionStore, clock: Clock
) -> None:
    llm = FakeLLM(["One.", "Two."])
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
    config_row: None, db_session_factory: sessionmaker[Session], store: SessionStore, clock: Clock
) -> None:
    r = runner(db_session_factory, store, FakeLLM(["a", "b"]), clock)
    web = (await run(r, "hi", ChannelKind.WEB))[-1]
    clock.now += timedelta(minutes=20)
    phone = (await run(r, "still there?", ChannelKind.PHONE))[-1]
    assert phone.session_id == web.session_id


async def test_after_the_continuity_window_a_new_session_starts(
    config_row: None, db_session_factory: sessionmaker[Session], store: SessionStore, clock: Clock
) -> None:
    r = runner(db_session_factory, store, FakeLLM(["a", "b"]), clock)
    first = (await run(r, "hi"))[-1]
    await store.clear_current()
    clock.now += timedelta(hours=5)
    assert (await run(r, "morning"))[-1].session_id != first.session_id


async def test_a_redis_miss_rebuilds_history_from_postgres(
    config_row: None, db_session_factory: sessionmaker[Session], store: SessionStore, clock: Clock, redis_client: Redis
) -> None:
    llm = FakeLLM(["One.", "Two."])
    r = runner(db_session_factory, store, llm, clock)
    first = (await run(r, "first"))[-1]
    redis_client.flushdb()  # Redis is disposable; Postgres is the record
    await run(r, "second", session_id=first.session_id)
    second_request, _ = llm.calls[1]
    assert [m["content"] for m in second_request.messages] == ["first", "One.", "second"]


async def test_llm_failure_answers_plainly_and_the_next_turn_still_alternates(
    config_row: None, db_session_factory: sessionmaker[Session], db_session: Session, store: SessionStore, clock: Clock
) -> None:
    failing = runner(db_session_factory, store, FakeLLM(fail=True), clock)
    failed = (await run(failing, "hello?"))[-1]
    assert isinstance(failed, TurnFailed) and failed.reply == FALLBACK_REPLY
    assert [m.role for m in conversation_repo.list_messages(db_session, failed.session_id)] == ["user"]

    llm = FakeLLM(["Back."])
    await run(runner(db_session_factory, store, llm, clock), "you there?", session_id=failed.session_id)
    request, _ = llm.calls[0]
    assert request.messages == [{"role": "user", "content": "hello?\n\nyou there?"}]


async def test_short_voice_turns_use_the_fast_model(
    config_row: None, db_session_factory: sessionmaker[Session], store: SessionStore, clock: Clock
) -> None:
    llm = FakeLLM(["Ten past six."])
    await run(runner(db_session_factory, store, llm, clock), "what time is it", ChannelKind.VOICE)
    _, kwargs = llm.calls[0]
    assert kwargs["model"] == "model-small"


async def test_boilerplate_replies_are_flagged(
    config_row: None, db_session_factory: sessionmaker[Session], store: SessionStore, clock: Clock
) -> None:
    done = (await run(runner(db_session_factory, store, FakeLLM(["Certainly! I'd be happy to help."]), clock), "x"))[-1]
    assert isinstance(done, TurnDone) and done.flagged


async def test_missing_config_fails_plainly(
    db_session_factory: sessionmaker[Session], store: SessionStore, clock: Clock
) -> None:
    llm = FakeLLM()
    assert isinstance((await run(runner(db_session_factory, store, llm, clock), "hi"))[-1], TurnFailed)
    assert llm.calls == []
