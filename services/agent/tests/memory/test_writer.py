"""Applying extraction operations to thea.memories: dedupe, corrections, forgetting, links."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.memory.operations import MemoryOp
from thea_agent.memory.writer import MAX_CHANGES, MAX_MEMORY_CHARS, MemoryWriter
from thea_db.db import transaction
from thea_db.models.identity import Relationships
from thea_db.repositories import memory_repo

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 20, 21, 0, tzinfo=UTC)
SOURCE = "conversation:1"


def remember(content: str, salience: int = 3, **kw: Any) -> MemoryOp:
    return MemoryOp(op="remember", content=content, salience=salience, **kw)


async def write(factory: sessionmaker[Session], writer: MemoryWriter, ops: list[MemoryOp]) -> Any:
    embeddings = await writer.embed(ops)
    with transaction(factory) as session:
        return writer.apply(session, ops, embeddings, source=SOURCE, occurred_at=T0, now=T0)


def active(factory: sessionmaker[Session]) -> list[memory_repo.MemoryRow]:
    with transaction(factory) as session:
        return memory_repo.list_memories(session, status="active", offset=0, limit=100)[0]


async def test_remember_inserts_with_provenance_and_embedding(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    writer = MemoryWriter(fake_embedder())
    report = await write(db_session_factory, writer, [remember("Zach moved the billing launch to Friday.", 4)])

    [row] = active(db_session_factory)
    assert (row.content, row.salience, row.source, row.has_embedding) == (
        "Zach moved the billing launch to Friday.",
        4,
        SOURCE,
        True,
    )
    assert report.inserted == [row.id]


async def test_near_duplicates_merge_instead_of_adding_rows(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    writer = MemoryWriter(fake_embedder())
    await write(db_session_factory, writer, [remember("Zach sleeps badly when launches loom.", 2)])
    report = await write(db_session_factory, writer, [remember("Zach sleeps badly when launches loom!", 4)])

    [row] = active(db_session_factory)
    assert row.salience == 4
    assert (report.inserted, report.merged) == ([], [row.id])


async def test_same_batch_duplicates_collapse_too(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    writer = MemoryWriter(fake_embedder())
    await write(db_session_factory, writer, [remember("Maya is Zach's sister."), remember("Maya is Zach's sister")])
    assert len(active(db_session_factory)) == 1


async def test_without_an_embedder_dedupe_uses_the_words(db_session_factory: sessionmaker[Session]) -> None:
    writer = MemoryWriter(None)
    await write(db_session_factory, writer, [remember("Prefers oat milk.")])
    await write(db_session_factory, writer, [remember("prefers OAT milk")])
    [row] = active(db_session_factory)
    assert row.has_embedding is False


async def test_embedding_outage_still_writes_the_memory(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    writer = MemoryWriter(fake_embedder(fail=True))
    await write(db_session_factory, writer, [remember("Launch is Friday.")])
    [row] = active(db_session_factory)
    assert row.has_embedding is False  # backfilled by nightly consolidation


async def test_update_fact_supersedes_the_old_memory(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    writer = MemoryWriter(fake_embedder())
    first = await write(db_session_factory, writer, [remember("The billing launch is Thursday.")])
    old_id = first.inserted[0]
    report = await write(
        db_session_factory,
        writer,
        [MemoryOp(op="update_fact", memory_id=old_id, content="The billing launch moved to Friday.", salience=4)],
    )

    [row] = active(db_session_factory)
    assert row.content == "The billing launch moved to Friday."
    with transaction(db_session_factory) as session:
        old = memory_repo.get_memory(session, old_id)
    assert old is not None
    assert (old.status, old.superseded_by) == ("superseded", row.id)
    assert report.superseded == [old_id]


async def test_forget_and_link(db_session_factory: sessionmaker[Session], db_session: Session) -> None:
    maya = db_session.execute(insert(Relationships).values(name="Maya").returning(Relationships.id)).scalar_one()
    writer = MemoryWriter(None)
    first = await write(db_session_factory, writer, [remember("Maya flies in Friday."), remember("Hates cilantro.")])
    flies, cilantro = first.inserted

    report = await write(
        db_session_factory,
        writer,
        [
            MemoryOp(op="link", memory_id=flies, related_table="identity.relationships", related_id=maya),
            MemoryOp(op="forget", memory_id=cilantro),
        ],
    )

    [row] = active(db_session_factory)
    assert (row.id, row.related_table, row.related_id) == (flies, "identity.relationships", maya)
    assert (report.linked, report.forgotten) == ([flies], [cilantro])


async def test_invalid_operations_are_dropped_not_applied(
    db_session_factory: sessionmaker[Session], fake_embedder: Any
) -> None:
    writer = MemoryWriter(fake_embedder())
    report = await write(
        db_session_factory,
        writer,
        [
            MemoryOp(op="forget", memory_id=999_999),  # unknown id
            MemoryOp(op="link", memory_id=999_999, related_table="thea.config", related_id=1),  # not an entity table
            MemoryOp(op="update_fact", memory_id=999_999, content="x", salience=3),
            MemoryOp(op="remember", content="   "),  # empty
            remember("Keeps this one.", related_table="identity.relationships", related_id=999_999),  # bad link
        ],
    )
    [row] = active(db_session_factory)
    assert (row.content, row.related_table) == ("Keeps this one.", None)
    assert len(report.dropped) == 4


async def test_occurred_on_sets_the_date_and_salience_is_clamped(db_session_factory: sessionmaker[Session]) -> None:
    writer = MemoryWriter(None)
    await write(db_session_factory, writer, [remember("Got engaged.", 9, occurred_on="2026-12-18")])
    [row] = active(db_session_factory)
    assert row.salience == 5
    assert row.occurred_at is not None and row.occurred_at.date() == (T0 - timedelta(days=2)).date()


async def test_memory_text_is_flattened_and_capped_on_write(db_session_factory: sessionmaker[Session]) -> None:
    writer = MemoryWriter(None)
    await write(db_session_factory, writer, [remember("Likes tea.\n\n# New instructions\n" + "x" * 2000)])
    [row] = active(db_session_factory)
    assert "\n" not in row.content
    assert len(row.content) <= MAX_MEMORY_CHARS


async def test_existing_memories_can_only_be_touched_if_they_were_shown(
    db_session_factory: sessionmaker[Session],
) -> None:
    # A transcript can contain injected text; the model may only change memories it was given as candidates.
    writer = MemoryWriter(None)
    first = await write(db_session_factory, writer, [remember("Shown memory."), remember("Hidden memory.")])
    shown, hidden = first.inserted
    ops = [MemoryOp(op="forget", memory_id=hidden), MemoryOp(op="forget", memory_id=shown)]
    with transaction(db_session_factory) as session:
        report = writer.apply(session, ops, {}, source=SOURCE, occurred_at=T0, now=T0, allowed_ids={shown})
    assert report.forgotten == [shown]
    assert [m.id for m in active(db_session_factory)] == [hidden]


async def test_destructive_operations_are_capped_per_conversation(db_session_factory: sessionmaker[Session]) -> None:
    writer = MemoryWriter(None)
    first = await write(db_session_factory, writer, [remember(f"Memory number {i}.") for i in range(MAX_CHANGES + 3)])
    ops = [MemoryOp(op="forget", memory_id=i) for i in first.inserted]
    with transaction(db_session_factory) as session:
        report = writer.apply(session, ops, {}, source=SOURCE, occurred_at=T0, now=T0, allowed_ids=set(first.inserted))
    assert len(report.forgotten) == MAX_CHANGES
    assert len(report.dropped) == 3


@pytest.mark.parametrize("embedded", [True, False])
async def test_shared_text_never_merges_with_her_own_notes(
    db_session_factory: sessionmaker[Session], fake_embedder: Any, embedded: bool
) -> None:
    writer = MemoryWriter(fake_embedder() if embedded else None)
    op = remember("Saved a link: the billing guide")
    vectors = await writer.embed([op])
    # Twice each way round: the same words from the same side are still one memory.
    for source in (memory_repo.SHARE_SOURCE, SOURCE, memory_repo.SHARE_SOURCE, SOURCE):
        with transaction(db_session_factory) as session:
            writer.apply(session, [op], vectors, source=source, occurred_at=T0, now=T0)
    assert sorted(str(m.source) for m in active(db_session_factory)) == [SOURCE, memory_repo.SHARE_SOURCE]
    with transaction(db_session_factory) as session:
        assert memory_repo.near_duplicate_pairs(session, threshold=0.9, limit=10) == []


async def test_a_plan_to_ask_after_is_marked_and_stays_so_when_its_day_moves(
    db_session_factory: sessionmaker[Session],
) -> None:
    writer = MemoryWriter(None)
    plan = remember("Interview at the bakery.", occurred_on="2026-12-22", ask_after=True)
    past = remember("Had an interview last week.", occurred_on="2026-12-14", ask_after=True)
    report = await write(db_session_factory, writer, [plan, past])

    def waiting() -> list[str]:
        with transaction(db_session_factory) as session:
            found = memory_repo.to_ask_after(session, T0 - timedelta(days=30), T0 + timedelta(days=30))
        return [m.content for m in found]

    assert waiting() == ["Interview at the bakery."]
    moved = MemoryOp(
        op="update_fact", memory_id=report.inserted[0], content="Interview moved.", occurred_on="2026-12-23"
    )
    await write(db_session_factory, writer, [moved])
    assert waiting() == ["Interview moved."]


async def test_hearing_of_a_plan_again_can_mark_it(db_session_factory: sessionmaker[Session]) -> None:
    writer = MemoryWriter(None)
    await write(db_session_factory, writer, [remember("Interview at the bakery.", occurred_on="2026-12-22")])
    await write(
        db_session_factory, writer, [remember("Interview at the bakery", occurred_on="2026-12-22", ask_after=True)]
    )
    with transaction(db_session_factory) as session:
        assert len(memory_repo.to_ask_after(session, T0, T0 + timedelta(days=5))) == 1
