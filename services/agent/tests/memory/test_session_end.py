"""Closing conversations: extraction runs, memories are written, and they come back next time."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import Extractor
from thea_agent.memory.operations import Extraction, ExtractionOutput, Jokes, MemoryOp
from thea_agent.memory.retrieval import Retriever
from thea_agent.memory.session_end import MAX_EXTRACTION_ATTEMPTS, SessionCloser
from thea_agent.memory.writer import MemoryWriter
from thea_agent.runtime import humor
from thea_agent.runtime.loop import TurnRunner, TurnStarted
from thea_db.db import transaction
from thea_db.models.thea import Config
from thea_db.repositories import conversation_repo, memory_repo
from thea_db.session_store import SessionStore

pytestmark = pytest.mark.integration

DAY1 = datetime(2026, 12, 22, 20, 0, tzinfo=UTC)


class FakeStructured:
    def __init__(self, *results: Extraction | Exception) -> None:
        self.results = list(results)
        self.calls: list[tuple[Any, dict[str, Any]]] = []

    async def structured(self, request: Any, **kwargs: Any) -> Any:
        self.calls.append((request, kwargs))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return ExtractionOutput.from_extraction(result)


@pytest.fixture
def config_row(db_session: Session) -> None:
    db_session.execute(
        insert(Config).values(name="THEA", default_model="model-big", fast_model="model-small", timezone="UTC")
    )


@pytest.fixture
async def store(redis_url: str, redis_client: Redis) -> AsyncIterator[SessionStore]:
    client = AsyncRedis.from_url(redis_url, decode_responses=True)
    yield SessionStore(client)
    await client.aclose()


def closer(
    factory: sessionmaker[Session], store: SessionStore, llm: FakeStructured, embedder: Any = None
) -> SessionCloser:
    return SessionCloser(
        session_factory=factory,
        store=store,
        extractor=Extractor(llm),
        writer=MemoryWriter(embedder),
        retriever=Retriever(factory, embedder),
    )


def conversation(factory: sessionmaker[Session], *messages: tuple[str, str]) -> int:
    with transaction(factory) as session:
        convo = conversation_repo.create_conversation(session, channel="web", started_at=DAY1)
        for i, (role, content) in enumerate(messages):
            conversation_repo.append_message(
                session, convo.id, role=role, content=content, channel="web", created_at=DAY1 + timedelta(minutes=i)
            )
        return convo.id


def remembered(factory: sessionmaker[Session]) -> list[memory_repo.MemoryRow]:
    with transaction(factory) as session:
        return memory_repo.list_memories(session, status="active", offset=0, limit=50)[0]


async def test_close_writes_memories_summary_and_ends_the_conversation(
    config_row: None, db_session_factory: sessionmaker[Session], store: SessionStore
) -> None:
    cid = conversation(db_session_factory, ("user", "Maya flies in Friday at six."), ("assistant", "Noted."))
    llm = FakeStructured(
        Extraction(
            summary="Maya's Friday flight.",
            operations=[MemoryOp(op="remember", content="Sister Maya flies in Friday at six.", salience=4)],
        )
    )
    result = await closer(db_session_factory, store, llm).close(cid, now=DAY1 + timedelta(hours=3))

    assert result is not None and result.report is not None and result.report.inserted
    [row] = remembered(db_session_factory)
    assert (row.content, row.source) == ("Sister Maya flies in Friday at six.", f"conversation:{cid}")
    with transaction(db_session_factory) as session:
        convo = conversation_repo.get_conversation(session, cid)
    assert convo is not None and convo.ended_at is not None and convo.summary == "Maya's Friday flight."
    assert llm.calls[0][1]["model"] == "model-small"  # extraction uses the fast model


async def test_privacy_mode_closes_without_extracting(
    config_row: None, db_session_factory: sessionmaker[Session], db_session: Session, store: SessionStore
) -> None:
    db_session.execute(update(Config).values(privacy_mode=True))
    cid = conversation(db_session_factory, ("user", "Something private."))
    llm = FakeStructured()
    result = await closer(db_session_factory, store, llm).close(cid, now=DAY1 + timedelta(hours=3))
    assert result is not None and result.skipped == "privacy_mode"
    assert llm.calls == [] and remembered(db_session_factory) == []


async def test_model_outage_leaves_the_conversation_open_for_the_next_sweep(
    config_row: None, db_session_factory: sessionmaker[Session], store: SessionStore
) -> None:
    cid = conversation(db_session_factory, ("user", "Launch is Friday."))
    llm = FakeStructured(LLMUnavailable("down"), Extraction(summary="Launch date.", operations=[]))
    c = closer(db_session_factory, store, llm)
    later = DAY1 + timedelta(hours=3)

    assert await c.sweep(now=later) == []
    with transaction(db_session_factory) as session:
        assert conversation_repo.idle_conversations(session, now=later, idle=timedelta(hours=2)) == [cid]
    [result] = await c.sweep(now=later)
    assert result.conversation_id == cid


async def test_already_closed_or_unknown_conversations_are_ignored(
    config_row: None, db_session_factory: sessionmaker[Session], store: SessionStore
) -> None:
    c = closer(db_session_factory, store, FakeStructured())
    assert await c.close(999_999, now=DAY1) is None
    cid = conversation(db_session_factory, ("user", "hi"))
    with transaction(db_session_factory) as session:
        conversation_repo.end_conversation(session, cid, ended_at=DAY1)
    assert await c.close(cid, now=DAY1) is None


async def test_a_fact_told_one_day_is_used_in_a_new_conversation_the_next_day(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    store: SessionStore,
    fake_llm: Any,
    fake_embedder: Any,
) -> None:
    """Phase 2 acceptance: tell her a fact, it's distilled when the session goes quiet, she uses it tomorrow."""
    clock = {"now": DAY1}
    embedder = fake_embedder()
    chat = fake_llm(["Good luck with it.", "Friday evening, at six."])
    runner = TurnRunner(
        session_factory=db_session_factory,
        store=store,
        llm=chat,
        clock=lambda: clock["now"],
        retriever=Retriever(db_session_factory, embedder),
    )
    [_ async for _ in runner.run("My sister Maya flies in Friday at six, I'm picking her up.", channel=ChannelKind.WEB)]

    extraction = FakeStructured(
        Extraction(
            summary="Maya's arrival.",
            operations=[
                MemoryOp(op="remember", content="Sister Maya flies in Friday at six; picking her up.", salience=4)
            ],
        )
    )
    clock["now"] = DAY1 + timedelta(hours=3)
    closed = await closer(db_session_factory, store, extraction, embedder).sweep(now=clock["now"])
    assert len(closed) == 1

    clock["now"] = DAY1 + timedelta(days=1)
    events = [e async for e in runner.run("remind me when my sister lands?", channel=ChannelKind.PHONE)]

    request, _ = chat.calls[1]
    assert "Sister Maya flies in Friday at six" in request.system[1]["text"]
    started = events[0]
    assert isinstance(started, TurnStarted)
    assert started.session_id != closed[0].conversation_id  # a new conversation, recalled from memory


async def test_privacy_switched_on_during_extraction_still_writes_nothing(
    config_row: None, db_session_factory: sessionmaker[Session], store: SessionStore
) -> None:
    cid = conversation(db_session_factory, ("user", "Maya flies in Friday."))

    class FlipsPrivacy(FakeStructured):
        async def structured(self, request: Any, **kwargs: Any) -> Any:
            with transaction(db_session_factory) as session:
                session.execute(update(Config).values(privacy_mode=True))
            return await super().structured(request, **kwargs)

    llm = FlipsPrivacy(Extraction(summary="x", operations=[MemoryOp(op="remember", content="Maya flies Friday.")]))
    result = await closer(db_session_factory, store, llm).close(cid, now=DAY1 + timedelta(hours=3))
    assert result is not None and result.skipped == "privacy_mode"
    assert remembered(db_session_factory) == []


async def test_a_conversation_touched_in_privacy_mode_is_never_distilled(
    config_row: None,
    db_session_factory: sessionmaker[Session],
    db_session: Session,
    store: SessionStore,
    redis_client: Redis,
    fake_llm: Any,
) -> None:
    # Privacy on for one turn, then switched off before the conversation goes idle.
    db_session.execute(update(Config).values(privacy_mode=True))
    runner = TurnRunner(session_factory=db_session_factory, store=store, llm=fake_llm(["ok"]), clock=lambda: DAY1)
    events = [e async for e in runner.run("Something private.", channel=ChannelKind.WEB)]
    started = events[0]
    assert isinstance(started, TurnStarted)
    db_session.execute(update(Config).values(privacy_mode=False))
    redis_client.flushdb()  # the marker must survive losing every cache

    llm = FakeStructured()
    result = await closer(db_session_factory, store, llm).close(started.session_id, now=DAY1 + timedelta(hours=3))
    assert result is not None and result.skipped == "privacy_mode"
    assert llm.calls == []


async def test_repeated_extraction_failures_stop_retrying(
    config_row: None, db_session_factory: sessionmaker[Session], store: SessionStore
) -> None:
    # A permanent failure must not cost an API call every sweep forever.
    cid = conversation(db_session_factory, ("user", "Launch is Friday."))
    llm = FakeStructured(*[LLMUnavailable("bad schema")] * MAX_EXTRACTION_ATTEMPTS)
    c = closer(db_session_factory, store, llm)
    later = DAY1 + timedelta(hours=3)

    results = [await c.sweep(now=later) for _ in range(MAX_EXTRACTION_ATTEMPTS)]

    assert results[:-1] == [[]] * (MAX_EXTRACTION_ATTEMPTS - 1)
    [given_up] = results[-1]
    assert (given_up.conversation_id, given_up.skipped) == (cid, "extraction_failed")
    assert len(llm.calls) == MAX_EXTRACTION_ATTEMPTS
    assert await c.sweep(now=later) == []  # closed: no further calls


async def test_the_jokes_of_a_conversation_are_learned_from_unless_it_was_private(
    config_row: None, db_session: Session, db_session_factory: sessionmaker[Session], store: SessionStore
) -> None:
    first = conversation(db_session_factory, ("user", "Toast is burnt."), ("assistant", "The toaster is plotting."))
    llm = FakeStructured(
        Extraction(summary="Toast.", jokes=Jokes(landed=["The toaster is plotting"])), Extraction(summary="More toast.")
    )
    await closer(db_session_factory, store, llm).close(first, now=DAY1 + timedelta(hours=3))
    assert humor.read(db_session, DAY1 + timedelta(hours=4)).bits == ("The toaster is plotting",)

    second = conversation(db_session_factory, ("user", "Toast again."))
    await closer(db_session_factory, store, llm).close(second, now=DAY1 + timedelta(hours=8))
    assert "The toaster is plotting" in llm.calls[1][0].messages[0]["content"]  # so it's recognized, not kept twice
