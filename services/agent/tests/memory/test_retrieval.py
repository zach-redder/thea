"""Per-turn recall: what she remembers for this message, within a latency budget."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.memory.operations import MemoryOp
from thea_agent.memory.retrieval import Retriever
from thea_agent.memory.writer import MemoryWriter
from thea_db.db import transaction
from thea_db.models.identity import Relationships
from thea_db.repositories import memory_repo

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)


async def seed(
    factory: sessionmaker[Session], embedder: Any, items: list[tuple[str, datetime]], **kw: Any
) -> list[int]:
    writer = MemoryWriter(embedder)
    ids: list[int] = []
    for content, when in items:
        ops = [MemoryOp(op="remember", content=content, salience=kw.get("salience", 3), **kw.get("extra", {}))]
        vectors = await writer.embed(ops)
        with transaction(factory) as session:
            ids += writer.apply(session, ops, vectors, source="conversation:1", occurred_at=when, now=when).inserted
    return ids


async def test_small_talk_skips_recall_entirely(db_session_factory: sessionmaker[Session], fake_embedder: Any) -> None:
    embedder = fake_embedder()
    await seed(db_session_factory, embedder, [("Zach says hey a lot.", NOW)])
    retriever = Retriever(db_session_factory, embedder)
    for text in ["hey", "Thanks!", "ok", "good night thea"]:
        assert await retriever.recall(text, now=NOW) == []
    assert embedder.queries == []


async def test_semantic_recall_returns_relevant_memories_only(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    embedder = fake_embedder()
    launch, _ = await seed(
        db_session_factory,
        embedder,
        [("Zach moved the billing launch to Friday.", NOW - timedelta(days=1)), ("Prefers oat milk.", NOW)],
    )
    recalled = await Retriever(db_session_factory, embedder).recall("how's the billing launch looking", now=NOW)
    assert [r.memory.id for r in recalled] == [launch]


async def test_keyword_recall_works_without_embeddings(db_session_factory: sessionmaker[Session]) -> None:
    [maya] = await seed(db_session_factory, None, [("Maya flies in Friday evening.", NOW)])
    recalled = await Retriever(db_session_factory, None).recall("when does Maya fly in?", now=NOW)
    assert [r.memory.id for r in recalled] == [maya]


async def test_naming_an_entity_recalls_memories_linked_to_it(
    db_session_factory: sessionmaker[Session], db_session: Session
) -> None:
    sister = db_session.execute(insert(Relationships).values(name="Maya").returning(Relationships.id)).scalar_one()
    [linked] = await seed(
        db_session_factory,
        None,
        [("Her flight lands at six on Friday.", NOW)],
        extra={"related_table": "identity.relationships", "related_id": sister},
    )
    recalled = await Retriever(db_session_factory, None).recall("anything new with maya?", now=NOW)
    assert [r.memory.id for r in recalled] == [linked]


async def test_newer_memories_outrank_equally_relevant_old_ones(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    embedder = fake_embedder()
    old, new = await seed(
        db_session_factory,
        embedder,
        [("Zach runs on Tuesdays.", NOW - timedelta(days=400)), ("Zach runs on Saturdays.", NOW - timedelta(days=3))],
    )
    recalled = await Retriever(db_session_factory, embedder).recall("when does zach go running", now=NOW)
    assert [r.memory.id for r in recalled][:2] == [new, old]


async def test_slow_embedding_falls_back_to_keyword_within_budget(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    class Slow:
        async def embed_documents(self, texts: list[str]) -> list[list[float]]:
            vectors: list[list[float]] = await fake_embedder().embed_documents(texts)
            return vectors

        async def embed_query(self, text: str) -> list[float]:
            await asyncio.sleep(5)
            raise AssertionError("should have been cancelled")

    [maya] = await seed(db_session_factory, fake_embedder(), [("Maya flies in Friday evening.", NOW)])
    started = asyncio.get_running_loop().time()
    recalled = await Retriever(db_session_factory, Slow(), budget_s=0.1).recall("when does maya fly in", now=NOW)
    assert asyncio.get_running_loop().time() - started < 1.0
    assert [r.memory.id for r in recalled] == [maya]


async def test_candidates_for_extraction_ignore_the_small_talk_rule(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    embedder = fake_embedder()
    [row] = await seed(db_session_factory, embedder, [("Zach says thanks to everyone.", NOW)])
    found = await Retriever(db_session_factory, embedder).candidates("thanks", limit=10)
    assert [m.id for m in found] == [row]


async def test_shared_text_is_recalled_but_never_offered_for_rewriting(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    embedder = fake_embedder()
    [own] = await seed(db_session_factory, embedder, [("Zach moved the billing launch to Friday.", NOW)])
    writer = MemoryWriter(embedder)
    op = MemoryOp(op="remember", content="Saved a link: billing launch checklist")
    vectors = await writer.embed([op])
    with transaction(db_session_factory) as session:
        [shared] = writer.apply(
            session, [op], vectors, source=memory_repo.SHARE_SOURCE, occurred_at=NOW, now=NOW
        ).inserted
    retriever = Retriever(db_session_factory, embedder)
    assert shared in [r.memory.id for r in await retriever.recall("billing launch", now=NOW)]
    assert [m.id for m in await retriever.candidates("billing launch", limit=10)] == [own]
