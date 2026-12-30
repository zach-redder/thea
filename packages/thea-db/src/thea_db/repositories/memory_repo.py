"""thea.memories: episodic memories, pgvector similarity and keyword search (docs/memory.md).

Embeddings are produced by the agent (Voyage); this module only stores and compares them.
Every read path except get/list hides non-active rows. Callers own the transaction.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Table, Text, and_, func, insert, literal, literal_column, or_, select, text, true, tuple_, update
from sqlalchemy import delete as sql_delete
from sqlalchemy.orm import Session

from thea_db.models.thea import Memories
from thea_db.repositories import profile_context_repo

_memories = cast(Table, Memories.__table__)

EMBEDDING_DIM = 1024  # ADR 0012: Voyage voyage-4 family
SALIENCE_RANGE = range(1, 6)
ACTIVE, SUPERSEDED, FORGOTTEN = "active", "superseded", "forgotten"
STATUSES = (ACTIVE, SUPERSEDED, FORGOTTEN)
# Full-text configuration; 'english' stems ("flies" ~ "fly"), which is what recall wants.
_TS_CONFIG = "english"
# `source` prefix of memories written from a connected account rather than a conversation.
ACCOUNT_SOURCE = "integration:"
CALENDAR_SOURCE = f"{ACCOUNT_SOURCE}calendar"  # a day of his own events in one memory
# Things sent from the phone's share sheet: page titles and text other people wrote.
SHARE_SOURCE = "phone:share"
LIFE_SALIENCE = 3  # the life log leaves out passing details


@dataclass(frozen=True)
class MemoryRow:
    id: int
    content: str
    occurred_at: datetime | None
    source: str | None
    related_table: str | None
    related_id: int | None
    salience: int | None
    status: str
    superseded_by: int | None
    last_recalled_at: datetime | None
    created_at: datetime | None
    has_embedding: bool
    ask_after: bool = False


@dataclass(frozen=True)
class Scored:
    memory: MemoryRow
    score: float  # cosine similarity (nearest) or normalized text rank (keyword), roughly 0..1


@dataclass(frozen=True)
class Pair:
    first: MemoryRow
    second: MemoryRow
    similarity: float


_COLUMNS = [c for c in _memories.c if c.name != "embedding"]
_HAS_EMBEDDING = _memories.c.embedding.is_not(None).label("has_embedding")


def _row(r: Any) -> MemoryRow:
    return MemoryRow(
        id=r["id"],
        content=r["content"],
        occurred_at=r["occurred_at"],
        source=r["source"],
        related_table=r["related_table"],
        related_id=r["related_id"],
        salience=r["salience"],
        status=r["status"] or ACTIVE,
        superseded_by=r["superseded_by"],
        last_recalled_at=r["last_recalled_at"],
        created_at=r["created_at"],
        has_embedding=bool(r["has_embedding"]),
        ask_after=r["notes"] == ASK_AFTER,
    )


def _select() -> Any:
    return select(*_COLUMNS, _HAS_EMBEDDING)


def _active() -> Any:
    return _memories.c.status == ACTIVE


def _shared(shared: bool | None) -> Any:
    """Only shared text (True), everything but (False), or both (None)."""
    if shared is None:
        return true()
    source = func.coalesce(_memories.c.source, "")
    return source == SHARE_SOURCE if shared else source != SHARE_SOURCE


def _check_embedding(embedding: Sequence[float]) -> None:
    if len(embedding) != EMBEDDING_DIM:
        raise ValueError(f"embedding must have {EMBEDDING_DIM} dimensions, got {len(embedding)}")


def insert_memory(
    session: Session,
    *,
    content: str,
    occurred_at: datetime,
    source: str,
    salience: int,
    created_at: datetime,
    embedding: Sequence[float] | None = None,
    related_table: str | None = None,
    related_id: int | None = None,
) -> MemoryRow:
    if salience not in SALIENCE_RANGE:
        raise ValueError(f"salience must be 1-5, got {salience}")
    if embedding is not None:
        _check_embedding(embedding)
    new_id = session.execute(
        insert(_memories)
        .values(
            content=content.strip(),
            embedding=list(embedding) if embedding is not None else None,
            occurred_at=occurred_at,
            source=source,
            salience=salience,
            status=ACTIVE,
            related_table=related_table,
            related_id=related_id,
            created_at=created_at,
        )
        .returning(_memories.c.id)
    ).scalar_one()
    found = get_memory(session, new_id)
    assert found is not None  # just inserted in this transaction
    return found


def get_memory(session: Session, memory_id: int) -> MemoryRow | None:
    r = session.execute(_select().where(_memories.c.id == memory_id)).mappings().first()
    return _row(r) if r else None


ASK_AFTER = "ask after"  # in notes: something to come, worth asking about once it's over


def set_ask_after(session: Session, memory_id: int, *, on: bool) -> None:
    session.execute(update(_memories).where(_memories.c.id == memory_id).values(notes=ASK_AFTER if on else None))


def to_ask_after(session: Session, begin: datetime, end: datetime) -> list[MemoryRow]:
    """What she wanted to ask about that happened in that time, what mattered most first."""
    rows = session.execute(
        _select()
        .where(
            _active(),
            _shared(False),
            _memories.c.notes == ASK_AFTER,
            _memories.c.occurred_at >= begin,
            _memories.c.occurred_at < end,
        )
        .order_by(_memories.c.salience.desc(), _memories.c.occurred_at.desc(), _memories.c.id)
    ).mappings()
    return [_row(r) for r in rows]


def from_source(session: Session, source: str, begin: datetime, end: datetime) -> list[MemoryRow]:
    """What an account said about that time, earliest first."""
    rows = session.execute(
        _select()
        .where(_active(), _memories.c.source == source, _memories.c.occurred_at >= begin, _memories.c.occurred_at < end)
        .order_by(_memories.c.occurred_at, _memories.c.id)
    ).mappings()
    return [_row(r) for r in rows]


def by_ids(session: Session, ids: Sequence[int], *, lock: bool = False) -> list[MemoryRow]:
    """`lock` takes a shared row lock, so a concurrent forget/delete waits for this transaction."""
    if not ids:
        return []
    query = _select().where(_memories.c.id.in_(list(ids))).order_by(_memories.c.id)
    rows = session.execute(query.with_for_update(read=True) if lock else query).mappings()
    return [_row(r) for r in rows]


def nearest(session: Session, embedding: Sequence[float], *, limit: int, shared: bool | None = None) -> list[Scored]:
    """Active, embedded memories by cosine similarity to `embedding`, best first."""
    _check_embedding(embedding)
    distance = _memories.c.embedding.cosine_distance(list(embedding))
    rows = session.execute(
        _select()
        .add_columns((1 - distance).label("score"))
        .where(_active(), _memories.c.embedding.is_not(None), _shared(shared))
        .order_by(distance, _memories.c.id)
        .limit(limit)
    ).mappings()
    return [Scored(_row(r), float(r["score"])) for r in rows]


def keyword(session: Session, query: str, *, limit: int, shared: bool | None = None) -> list[Scored]:
    """Active memories matching any meaningful word of `query` (full-text, stemmed), best first."""
    # OR the query's lexemes: recall wants "maya" OR "fly", not a phrase match.
    lexemes = session.execute(
        text("SELECT array_to_string(tsvector_to_array(to_tsvector(:cfg, :q)), ' | ')"),
        {"cfg": _TS_CONFIG, "q": query},
    ).scalar_one()
    if not lexemes:
        return []
    tsquery = func.to_tsquery(literal_column(f"'{_TS_CONFIG}'"), lexemes)
    document = func.to_tsvector(literal_column(f"'{_TS_CONFIG}'"), _memories.c.content)
    # Normalization 32 maps rank r to r / (r + 1), keeping scores in 0..1.
    rank = func.ts_rank_cd(document, tsquery, 32)
    rows = session.execute(
        _select()
        .add_columns(rank.label("score"))
        .where(_active(), document.op("@@")(tsquery), _shared(shared))
        .order_by(rank.desc(), _memories.c.id)
        .limit(limit)
    ).mappings()
    return [Scored(_row(r), float(r["score"])) for r in rows]


def _normalized(column: Any) -> Any:
    return func.btrim(func.regexp_replace(func.lower(column), "[^a-z0-9]+", " ", "g"))


def find_same_text(session: Session, content: str, *, shared: bool | None = None) -> MemoryRow | None:
    """An active memory with the same words, ignoring case, spacing and punctuation."""
    r = (
        session.execute(
            _select()
            .where(_active(), _normalized(_memories.c.content) == _normalized(literal(content, Text)), _shared(shared))
            .order_by(_memories.c.id)
            .limit(1)
        )
        .mappings()
        .first()
    )
    return _row(r) if r else None


def has_from(session: Session, source: str, occurred_at: datetime) -> bool:
    """Whether this source already wrote a memory for this moment, forgotten ones included."""
    query = select(_memories.c.id).where(_memories.c.source == source, _memories.c.occurred_at == occurred_at)
    return session.execute(query.limit(1)).first() is not None


def linked(session: Session, refs: Sequence[tuple[str, int]], *, limit: int) -> list[MemoryRow]:
    """Active memories attached to any of the (related_table, related_id) entities, newest first."""
    if not refs:
        return []
    rows = session.execute(
        _select()
        .where(_active(), tuple_(_memories.c.related_table, _memories.c.related_id).in_(list(refs)))
        .order_by(_memories.c.occurred_at.desc().nulls_last(), _memories.c.id.desc())
        .limit(limit)
    ).mappings()
    return [_row(r) for r in rows]


def merge_into(session: Session, memory_id: int, *, salience: int, occurred_at: datetime) -> MemoryRow | None:
    """Fold a repeated statement into an existing memory: keep the higher salience and the later date."""
    session.execute(
        update(_memories)
        .where(_memories.c.id == memory_id)
        .values(
            salience=func.greatest(func.coalesce(_memories.c.salience, 0), salience),
            occurred_at=func.greatest(func.coalesce(_memories.c.occurred_at, occurred_at), occurred_at),
        )
    )
    return get_memory(session, memory_id)


def supersede(session: Session, old_id: int, new_id: int) -> None:
    # The old version stops being searchable; only the correction is recalled.
    session.execute(
        update(_memories)
        .where(_memories.c.id == old_id)
        .values(status=SUPERSEDED, superseded_by=new_id, embedding=None)
    )


def _with_history(session: Session, memory_id: int) -> list[int]:
    """The memory plus every earlier version that was corrected or merged into it, transitively."""
    chain = select(_memories.c.id).where(_memories.c.id == memory_id).cte("chain", recursive=True)
    older = _memories.alias("older")
    chain = chain.union(select(older.c.id).where(older.c.superseded_by == chain.c.id))
    return [int(r[0]) for r in session.execute(select(chain.c.id))]


def forget(session: Session, memory_id: int) -> bool:
    """Honor "forget that": hide it and its earlier versions everywhere, dropping embeddings (docs/memory.md)."""
    ids = _with_history(session, memory_id)
    if not ids:
        return False
    session.execute(update(_memories).where(_memories.c.id.in_(ids)).values(status=FORGOTTEN, embedding=None))
    profile_context_repo.clear_living_context(session)  # may summarize what was just forgotten
    return True


def delete(session: Session, memory_id: int) -> bool:
    """Erase it and every earlier version of it (the memory browser's delete), so no copy survives."""
    ids = _with_history(session, memory_id)
    if not ids:
        return False
    # Anything else pointing into the chain (shouldn't happen, but no dangling references).
    session.execute(
        update(_memories)
        .where(_memories.c.superseded_by.in_(ids), _memories.c.id.not_in(ids))
        .values(superseded_by=None)
    )
    session.execute(sql_delete(_memories).where(_memories.c.id.in_(ids)))
    profile_context_repo.clear_living_context(session)
    return True


def link(session: Session, memory_id: int, related_table: str, related_id: int) -> bool:
    result = session.execute(
        update(_memories)
        .where(_memories.c.id == memory_id)
        .values(related_table=related_table, related_id=related_id)
        .returning(_memories.c.id)
    )
    return result.first() is not None


def mark_recalled(session: Session, ids: Sequence[int], *, at: datetime) -> None:
    if ids:
        session.execute(update(_memories).where(_memories.c.id.in_(list(ids))).values(last_recalled_at=at))


def list_memories(
    session: Session, *, status: str | None, offset: int, limit: int, search: str | None = None
) -> tuple[list[MemoryRow], int]:
    """Newest first; `status=None` lists every status. `search` is a case-insensitive literal substring."""
    condition = _memories.c.status == status if status else true()
    if search:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        condition = and_(condition, _memories.c.content.ilike(f"%{escaped}%", escape="\\"))
    total = session.execute(select(func.count()).select_from(_memories).where(condition)).scalar_one()
    rows = session.execute(
        _select()
        .where(condition)
        .order_by(_memories.c.created_at.desc().nulls_last(), _memories.c.id.desc())
        .offset(offset)
        .limit(limit)
    ).mappings()
    return [_row(r) for r in rows], int(total)


def life_log(session: Session, *, offset: int, limit: int, search: str | None = None) -> tuple[list[MemoryRow], int]:
    """What mattered or happened, by when it happened: useful memories and up, account days, things he shared."""
    source = _memories.c.source
    condition = and_(
        _active(),
        _memories.c.occurred_at.is_not(None),
        or_(
            _memories.c.salience >= LIFE_SALIENCE,
            source.startswith(ACCOUNT_SOURCE, autoescape=True),
            source.startswith("phone:", autoescape=True),
        ),
    )
    if search:
        condition = and_(condition, _memories.c.content.icontains(search, autoescape=True))
    total = session.execute(select(func.count()).select_from(_memories).where(condition)).scalar_one()
    newest = (_memories.c.occurred_at.desc(), _memories.c.id.desc())
    rows = session.execute(_select().where(condition).order_by(*newest).offset(offset).limit(limit)).mappings()
    return [_row(r) for r in rows], int(total)


def missing_embeddings(session: Session, *, limit: int) -> list[MemoryRow]:
    rows = session.execute(
        _select().where(_active(), _memories.c.embedding.is_(None)).order_by(_memories.c.id).limit(limit)
    ).mappings()
    return [_row(r) for r in rows]


def set_embedding(session: Session, memory_id: int, embedding: Sequence[float]) -> None:
    _check_embedding(embedding)
    session.execute(update(_memories).where(_memories.c.id == memory_id).values(embedding=list(embedding)))


def near_duplicate_pairs(session: Session, *, threshold: float, limit: int) -> list[Pair]:
    """Pairs of active memories at or above `threshold` cosine similarity, most similar first.

    Account events are left out: two days' events can read almost the same and still both have happened.
    So is shared text, which must not pass for one of her own notes.
    """
    a = _memories.alias("a")
    b = _memories.alias("b")
    similarity = (1 - a.c.embedding.cosine_distance(b.c.embedding)).label("similarity")
    rows = session.execute(
        select(a.c.id.label("a_id"), b.c.id.label("b_id"), similarity)
        .where(
            a.c.id < b.c.id,
            a.c.status == ACTIVE,
            b.c.status == ACTIVE,
            a.c.embedding.is_not(None),
            b.c.embedding.is_not(None),
            *(func.coalesce(m.c.source, "").not_like(f"{ACCOUNT_SOURCE}%") for m in (a, b)),
            *(func.coalesce(m.c.source, "") != SHARE_SOURCE for m in (a, b)),
            a.c.embedding.cosine_distance(b.c.embedding) <= 1 - threshold,
        )
        .order_by(similarity.desc(), a.c.id, b.c.id)
        .limit(limit)
    ).all()
    found = {m.id: m for m in by_ids(session, [x for r in rows for x in (r.a_id, r.b_id)])}
    return [Pair(found[r.a_id], found[r.b_id], float(r.similarity)) for r in rows]


def created_since(session: Session, since: datetime, *, limit: int) -> list[MemoryRow]:
    """Active memories written at or after `since`, newest first.

    Shared pages are left out: this feeds the narrative, which ends up in the system prompt.
    """
    rows = session.execute(
        _select()
        .where(
            _active(),
            _memories.c.created_at >= since,
            _shared(False),
        )
        .order_by(_memories.c.created_at.desc(), _memories.c.id.desc())
        .limit(limit)
    ).mappings()
    return [_row(r) for r in rows]
