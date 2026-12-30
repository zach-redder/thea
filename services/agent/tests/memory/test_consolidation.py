"""Nightly consolidation: backfill missing vectors, then fold near-duplicates together."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.memory.consolidation import Consolidator
from thea_db.db import transaction
from thea_db.repositories import memory_repo

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 24, 8, 30, tzinfo=UTC)


def add(factory: sessionmaker[Session], content: str, *, days_ago: int, salience: int = 3) -> int:
    with transaction(factory) as session:
        return memory_repo.insert_memory(
            session,
            content=content,
            occurred_at=NOW - timedelta(days=days_ago),
            source="conversation:1",
            salience=salience,
            created_at=NOW - timedelta(days=days_ago),
        ).id


def rows(factory: sessionmaker[Session]) -> dict[int, memory_repo.MemoryRow]:
    with transaction(factory) as session:
        return {m.id: m for m in memory_repo.list_memories(session, status=None, offset=0, limit=100)[0]}


async def test_backfills_embeddings_then_merges_near_duplicates(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    # Written during a Voyage outage, so no vectors, and worded differently enough to dodge same-text dedupe.
    older = add(db_session_factory, "Zach is allergic to peanuts.", days_ago=30, salience=4)
    newer = add(db_session_factory, "Zach: allergic to peanuts!!", days_ago=2, salience=2)
    other = add(db_session_factory, "Prefers window seats on flights.", days_ago=5)

    report = await Consolidator(db_session_factory, fake_embedder()).run(now=NOW)

    after = rows(db_session_factory)
    assert after[older].has_embedding and after[other].has_embedding
    assert not after[newer].has_embedding  # folded copies stop being searchable
    assert report.embedded == 3
    keeper, folded = after[older], after[newer]  # higher salience wins
    assert (keeper.status, keeper.salience) == ("active", 4)
    assert keeper.occurred_at == NOW - timedelta(days=2)  # the later date carries over
    assert (folded.status, folded.superseded_by) == ("superseded", older)
    assert after[other].status == "active"
    assert report.merged == 1


async def test_without_an_embedder_consolidation_is_a_no_op(db_session_factory: sessionmaker[Session]) -> None:
    add(db_session_factory, "Likes tea.", days_ago=1)
    report = await Consolidator(db_session_factory, None).run(now=NOW)
    assert (report.embedded, report.merged) == (0, 0)


async def test_embedding_outage_skips_backfill_without_failing(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    add(db_session_factory, "Likes tea.", days_ago=1)
    report = await Consolidator(db_session_factory, fake_embedder(fail=True)).run(now=NOW)
    assert report.embedded == 0
