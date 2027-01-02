"""thea.memories and the entity directory over the real test database. Synthetic data only."""

import math
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert
from sqlalchemy.orm import Session

from thea_db.models.identity import Goals, Projects, Relationships
from thea_db.repositories import entity_repo, memory_repo

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
DIM = memory_repo.EMBEDDING_DIM


def vec(*weights: float) -> list[float]:
    """A unit vector whose first components are `weights` (the rest zero)."""
    v = list(weights) + [0.0] * (DIM - len(weights))
    norm = math.sqrt(sum(x * x for x in v))
    return [x / norm for x in v]


def add(session: Session, content: str, embedding: list[float] | None = None, **kw: object) -> memory_repo.MemoryRow:
    values: dict[str, object] = {"occurred_at": T0, "source": "conversation:1", "salience": 3, "created_at": T0}
    values.update(kw)
    return memory_repo.insert_memory(session, content=content, embedding=embedding, **values)  # type: ignore[arg-type]


def test_insert_and_get_round_trip(db_session: Session) -> None:
    row = add(db_session, "Zach is moving the launch to Friday.", vec(1, 0), salience=4)
    got = memory_repo.get_memory(db_session, row.id)
    assert got == row
    assert (got.status, got.salience, got.has_embedding, got.source) == ("active", 4, True, "conversation:1")


def test_insert_rejects_salience_out_of_range(db_session: Session) -> None:
    with pytest.raises(ValueError, match="salience"):
        add(db_session, "x", salience=9)


def test_nearest_ranks_by_cosine_similarity_and_skips_inactive_or_unembedded(db_session: Session) -> None:
    close = add(db_session, "launch moved to Friday", vec(1, 0.1))
    far = add(db_session, "likes oat milk", vec(0, 1))
    gone = add(db_session, "launch was Thursday", vec(1, 0))
    memory_repo.forget(db_session, gone.id)
    add(db_session, "no vector yet")

    hits = memory_repo.nearest(db_session, vec(1, 0), limit=5)

    assert [h.memory.id for h in hits] == [close.id, far.id]
    assert hits[0].score == pytest.approx(1 / math.sqrt(1.01), abs=1e-4)
    assert hits[1].score == pytest.approx(0.0, abs=1e-4)


def test_keyword_search_finds_active_memories_by_words(db_session: Session) -> None:
    hit = add(db_session, "Maya flies in Friday evening.")
    add(db_session, "Prefers oat milk in coffee.")
    hidden = add(db_session, "Maya used to live in Denver.")
    memory_repo.forget(db_session, hidden.id)

    hits = memory_repo.keyword(db_session, "when does maya fly in?", limit=5)

    assert [h.memory.id for h in hits] == [hit.id]
    assert 0 < hits[0].score < 1


def test_find_same_text_ignores_case_and_punctuation(db_session: Session) -> None:
    row = add(db_session, "Prefers oat milk in coffee.")
    assert memory_repo.find_same_text(db_session, "prefers  OAT milk in coffee") == row
    assert memory_repo.find_same_text(db_session, "prefers soy milk") is None


def test_merge_keeps_the_higher_salience_and_later_date(db_session: Session) -> None:
    row = add(db_session, "Tired this week.", salience=2)
    merged = memory_repo.merge_into(db_session, row.id, salience=4, occurred_at=T0 + timedelta(days=2))
    assert merged is not None
    assert (merged.salience, merged.occurred_at) == (4, T0 + timedelta(days=2))
    again = memory_repo.merge_into(db_session, row.id, salience=1, occurred_at=T0)
    assert again is not None
    assert (again.salience, again.occurred_at) == (4, T0 + timedelta(days=2))


def test_supersede_points_the_old_memory_at_the_new_one(db_session: Session) -> None:
    old = add(db_session, "Launch is Thursday.", vec(1, 0))
    new = add(db_session, "Launch moved to Friday.", vec(1, 0.2))
    memory_repo.supersede(db_session, old.id, new.id)
    got = memory_repo.get_memory(db_session, old.id)
    assert got is not None
    assert (got.status, got.superseded_by) == ("superseded", new.id)
    assert [h.memory.id for h in memory_repo.nearest(db_session, vec(1, 0), limit=5)] == [new.id]


def test_forget_clears_the_embedding_and_delete_removes_the_row(db_session: Session) -> None:
    old = add(db_session, "Launch is Thursday.", vec(1, 0))
    new = add(db_session, "Launch moved to Friday.", vec(1, 0))
    memory_repo.supersede(db_session, old.id, new.id)

    assert memory_repo.forget(db_session, new.id) is True
    forgotten = memory_repo.get_memory(db_session, new.id)
    assert forgotten is not None
    assert (forgotten.status, forgotten.has_embedding) == ("forgotten", False)

    # Deleting a memory takes its earlier versions with it: no copy of what was said survives.
    assert memory_repo.delete(db_session, new.id) is True
    assert memory_repo.get_memory(db_session, new.id) is None
    assert memory_repo.get_memory(db_session, old.id) is None
    assert memory_repo.delete(db_session, new.id) is False


def test_link_and_linked(db_session: Session) -> None:
    row = add(db_session, "Maya flies in Friday.")
    add(db_session, "Unrelated.")
    assert memory_repo.link(db_session, row.id, "identity.relationships", 7) is True
    found = memory_repo.linked(db_session, [("identity.relationships", 7)], limit=5)
    assert [m.id for m in found] == [row.id]
    assert memory_repo.linked(db_session, [], limit=5) == []


def test_mark_recalled_and_list_newest_first(db_session: Session) -> None:
    a = add(db_session, "first", created_at=T0)
    b = add(db_session, "second", created_at=T0 + timedelta(hours=1))
    c = add(db_session, "third", created_at=T0 + timedelta(hours=2))
    memory_repo.forget(db_session, c.id)
    memory_repo.mark_recalled(db_session, [a.id], at=T0 + timedelta(days=1))

    items, total = memory_repo.list_memories(db_session, status="active", offset=0, limit=10)
    assert ([m.id for m in items], total) == ([b.id, a.id], 2)
    assert items[1].last_recalled_at == T0 + timedelta(days=1)
    everything, total_all = memory_repo.list_memories(db_session, status=None, offset=0, limit=2)
    assert ([m.id for m in everything], total_all) == ([c.id, b.id], 3)


def test_list_with_what_matters_most_first(db_session: Session) -> None:
    small = add(db_session, "small", salience=1, created_at=T0 + timedelta(hours=2))
    usual = add(db_session, "usual", salience=3, created_at=T0)
    newer = add(db_session, "newer", salience=3, created_at=T0 + timedelta(hours=1))
    big = add(db_session, "big", salience=5, created_at=T0)
    rows, _ = memory_repo.list_memories(db_session, status="active", offset=0, limit=10, by_weight=True)
    assert [m.id for m in rows] == [big.id, newer.id, usual.id, small.id]


def test_near_duplicate_pairs_and_embedding_backfill(db_session: Session) -> None:
    a = add(db_session, "launch moved to Friday", vec(1, 0.05))
    b = add(db_session, "the launch is now Friday", vec(1, 0))
    add(db_session, "likes oat milk", vec(0, 1))
    bare = add(db_session, "needs a vector")

    pairs = memory_repo.near_duplicate_pairs(db_session, threshold=0.95, limit=10)
    assert [(p.first.id, p.second.id) for p in pairs] == [(a.id, b.id)]

    assert [m.id for m in memory_repo.missing_embeddings(db_session, limit=10)] == [bare.id]
    memory_repo.set_embedding(db_session, bare.id, vec(0, 0, 1))
    assert memory_repo.missing_embeddings(db_session, limit=10) == []


def test_entity_directory_lists_people_projects_and_goals(db_session: Session) -> None:
    maya = db_session.execute(
        insert(Relationships).values(name="Maya", relationship_type="sister").returning(Relationships.id)
    ).scalar_one()
    launch = db_session.execute(
        insert(Projects).values(project_name="Billing launch", status="active").returning(Projects.id)
    ).scalar_one()
    sleep = db_session.execute(insert(Goals).values(goal="Sleep by midnight").returning(Goals.id)).scalar_one()

    entities = entity_repo.directory(db_session)

    assert {(e.table, e.id, e.name) for e in entities} == {
        ("identity.relationships", maya, "Maya"),
        ("identity.projects", launch, "Billing launch"),
        ("identity.goals", sleep, "Sleep by midnight"),
    }
    assert entity_repo.exists(db_session, "identity.projects", launch) is True
    assert entity_repo.exists(db_session, "identity.projects", launch + 1000) is False
    assert entity_repo.exists(db_session, "thea.config", 1) is False  # not an entity table


def test_list_memories_searches_text_literally(db_session: Session) -> None:
    oat = add(db_session, "Prefers oat milk in coffee.")
    add(db_session, "Runs on Saturdays.")
    pct = add(db_session, "Wants a 100% refund.")
    rows, total = memory_repo.list_memories(db_session, status=None, offset=0, limit=10, search="OAT milk")
    assert ([r.id for r in rows], total) == ([oat.id], 1)
    rows, _ = memory_repo.list_memories(db_session, status=None, offset=0, limit=10, search="100%")
    assert [r.id for r in rows] == [pct.id]
    rows, _ = memory_repo.list_memories(db_session, status=None, offset=0, limit=10, search="%")
    assert [r.id for r in rows] == [pct.id]  # % is a character here, not a wildcard


def test_forget_and_delete_cover_every_earlier_version(db_session: Session) -> None:
    v1 = add(db_session, "Launch is Wednesday.", vec(1, 0))
    v2 = add(db_session, "Launch is Thursday.", vec(1, 0))
    v3 = add(db_session, "Launch is Friday.", vec(1, 0))
    memory_repo.supersede(db_session, v1.id, v2.id)
    memory_repo.supersede(db_session, v2.id, v3.id)
    other = add(db_session, "Unrelated.")
    old = memory_repo.get_memory(db_session, v1.id)
    assert old is not None and old.has_embedding is False  # superseded rows stop being searchable

    assert memory_repo.forget(db_session, v3.id)
    assert {m.status for m in memory_repo.by_ids(db_session, [v1.id, v2.id, v3.id])} == {"forgotten"}

    assert memory_repo.delete(db_session, v3.id)
    assert memory_repo.by_ids(db_session, [v1.id, v2.id, v3.id]) == []
    assert memory_repo.get_memory(db_session, other.id) is not None
