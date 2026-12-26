"""Embeds memories (Voyage) and applies extraction operations to thea.memories.

The only module that calls Voyage (AGENTS.md invariant 1). Embedding happens before the database
transaction, so a slow or failing Voyage call never holds a transaction open; on failure the
memory is written without a vector and nightly consolidation backfills it (ADR 0012).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from typing import Protocol

from sqlalchemy.orm import Session
from voyageai.client_async import AsyncClient as VoyageClient

from thea_agent.memory.operations import MemoryOp
from thea_agent.runtime.context_builder import MAX_MEMORY_CHARS, clean_memory_text
from thea_db.repositories import entity_repo, memory_repo

logger = logging.getLogger(__name__)

DOCUMENT_MODEL = "voyage-4"
QUERY_MODEL = "voyage-4-lite"  # same embedding space as voyage-4, faster for per-turn queries
# At or above this cosine similarity a new statement is the same memory said again.
DEDUPE_SIMILARITY = 0.90
DEFAULT_SALIENCE = 3
# Most a single conversation may change or remove; a real one rarely needs more than two or three.
MAX_CHANGES = 5
__all__ = ["MAX_CHANGES", "MAX_MEMORY_CHARS", "EmbeddingUnavailable", "MemoryWriter", "VoyageEmbedder", "make_voyage"]
VOYAGE_TIMEOUT_S = 10.0


class EmbeddingUnavailable(Exception):
    """Voyage couldn't produce embeddings (no key, outage, timeout)."""


class Embedder(Protocol):
    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    async def embed_query(self, text: str) -> list[float]: ...


class VoyageEmbedder:
    def __init__(self, client: VoyageClient) -> None:
        self._client = client

    async def _embed(self, texts: list[str], *, model: str, input_type: str) -> list[list[float]]:
        try:
            result = await self._client.embed(
                texts, model=model, input_type=input_type, output_dimension=memory_repo.EMBEDDING_DIM
            )
        except Exception as err:  # the SDK raises a family of error types; all mean "no vectors this time"
            raise EmbeddingUnavailable(type(err).__name__) from err
        return [[float(x) for x in v] for v in result.embeddings]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._embed(texts, model=DOCUMENT_MODEL, input_type="document")

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([text], model=QUERY_MODEL, input_type="query"))[0]


def make_voyage(api_key: str) -> VoyageEmbedder:
    return VoyageEmbedder(VoyageClient(api_key=api_key, max_retries=1, timeout=VOYAGE_TIMEOUT_S))


@dataclass
class WriteReport:
    inserted: list[int] = field(default_factory=list)
    merged: list[int] = field(default_factory=list)
    superseded: list[int] = field(default_factory=list)
    forgotten: list[int] = field(default_factory=list)
    linked: list[int] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)

    @property
    def written(self) -> int:
        return len(self.inserted) + len(self.merged) + len(self.superseded)


def _clamp(salience: int | None) -> int:
    value = DEFAULT_SALIENCE if salience is None else salience
    return min(max(value, min(memory_repo.SALIENCE_RANGE)), max(memory_repo.SALIENCE_RANGE))


def _when(op: MemoryOp, default: datetime) -> datetime:
    if op.occurred_on:
        try:
            return datetime.combine(date.fromisoformat(op.occurred_on), time(12, 0), tzinfo=UTC)
        except ValueError:
            logger.info("ignoring unparseable occurred_on %r", op.occurred_on)
    return default


def _text(op: MemoryOp) -> str | None:
    content = clean_memory_text(op.content or "")
    return content or None


class MemoryWriter:
    def __init__(self, embedder: Embedder | None) -> None:
        self._embedder = embedder

    async def embed(self, ops: Sequence[MemoryOp]) -> dict[str, list[float]]:
        """Vectors for every new or corrected memory text, keyed by text. Empty when unavailable."""
        texts = sorted({t for op in ops if op.op in ("remember", "update_fact") and (t := _text(op))})
        if not texts or self._embedder is None:
            return {}
        try:
            vectors = await self._embedder.embed_documents(texts)
        except EmbeddingUnavailable as err:
            logger.warning("embedding unavailable (%s); writing memories without vectors", err)
            return {}
        return dict(zip(texts, vectors, strict=True))

    def apply(
        self,
        session: Session,
        ops: Sequence[MemoryOp],
        embeddings: dict[str, list[float]],
        *,
        source: str,
        occurred_at: datetime,
        now: datetime,
        allowed_ids: set[int] | None = None,
    ) -> WriteReport:
        """Apply in order inside the caller's transaction; invalid operations are dropped and reported.

        `allowed_ids` limits update_fact/forget/link to memories the model was shown: a transcript can
        carry injected text, so it must not be able to name arbitrary ids. At most MAX_CHANGES of those
        operations apply per call.
        """
        report = WriteReport()
        changes = 0
        for op in ops:
            if op.op != "remember":
                if allowed_ids is not None and op.memory_id not in allowed_ids:
                    report.dropped.append(f"{op.op}: memory_id was not among the candidates")
                    logger.info("dropped memory op %s: memory_id not among candidates", op.op)
                    continue
                if changes >= MAX_CHANGES:
                    report.dropped.append(f"{op.op}: over the per-conversation change limit")
                    logger.info("dropped memory op %s: over the change limit", op.op)
                    continue
                changes += 1
            reason = self._apply_one(
                session, op, embeddings, source=source, occurred_at=occurred_at, now=now, report=report
            )
            if reason:
                report.dropped.append(f"{op.op}: {reason}")
                logger.info("dropped memory op %s: %s", op.op, reason)
        return report

    def _apply_one(
        self,
        session: Session,
        op: MemoryOp,
        embeddings: dict[str, list[float]],
        *,
        source: str,
        occurred_at: datetime,
        now: datetime,
        report: WriteReport,
    ) -> str | None:
        if op.op == "remember":
            return self._remember(
                session, op, embeddings, source=source, occurred_at=occurred_at, now=now, report=report
            )
        existing = memory_repo.get_memory(session, op.memory_id) if op.memory_id is not None else None
        if existing is None or existing.status != memory_repo.ACTIVE:
            return "unknown or inactive memory_id"
        if op.op == "forget":
            memory_repo.forget(session, existing.id)
            report.forgotten.append(existing.id)
            return None
        if op.op == "link":
            if not (op.related_table and op.related_id is not None):
                return "link needs related_table and related_id"
            if not entity_repo.exists(session, op.related_table, op.related_id):
                return "unknown entity"
            memory_repo.link(session, existing.id, op.related_table, op.related_id)
            report.linked.append(existing.id)
            return None
        # update_fact: the correction wins; the old memory points at it (never silently kept).
        content = _text(op)
        if content is None:
            return "update_fact needs content"
        new = memory_repo.insert_memory(
            session,
            content=content,
            embedding=embeddings.get(content),
            occurred_at=_when(op, occurred_at),
            # A correction may keep most of what someone else wrote, so it stays marked as theirs.
            source=memory_repo.SHARE_SOURCE if existing.source == memory_repo.SHARE_SOURCE else source,
            salience=_clamp(op.salience if op.salience is not None else existing.salience),
            created_at=now,
            related_table=existing.related_table,
            related_id=existing.related_id,
        )
        memory_repo.supersede(session, existing.id, new.id)
        self._ask_after(session, new.id, op, existing.ask_after, now)
        report.superseded.append(existing.id)
        report.inserted.append(new.id)
        return None

    @staticmethod
    def _ask_after(session: Session, memory_id: int, op: MemoryOp, wanted: bool, now: datetime) -> None:
        """Only what has a date and is still to come: she asks about it the day after."""
        if wanted and op.occurred_on and _when(op, now).date() >= now.date():
            memory_repo.set_ask_after(session, memory_id, on=True)

    def _remember(
        self,
        session: Session,
        op: MemoryOp,
        embeddings: dict[str, list[float]],
        *,
        source: str,
        occurred_at: datetime,
        now: datetime,
        report: WriteReport,
    ) -> str | None:
        content = _text(op)
        if content is None:
            return "remember needs content"
        when, salience, vector = _when(op, occurred_at), _clamp(op.salience), embeddings.get(content)

        shared = source == memory_repo.SHARE_SOURCE  # other people's words never merge with her own notes
        duplicate = None
        if vector is not None:
            hits = memory_repo.nearest(session, vector, limit=1, shared=shared)
            if hits and hits[0].score >= DEDUPE_SIMILARITY:
                duplicate = hits[0].memory
        if duplicate is None:
            duplicate = memory_repo.find_same_text(session, content, shared=shared)
        if duplicate is not None:
            memory_repo.merge_into(session, duplicate.id, salience=salience, occurred_at=when)
            self._ask_after(session, duplicate.id, op, op.ask_after, now)
            if duplicate.id not in report.inserted:
                report.merged.append(duplicate.id)
            return None

        related_table, related_id = op.related_table, op.related_id
        if related_table or related_id is not None:
            if not (
                related_table and related_id is not None and entity_repo.exists(session, related_table, related_id)
            ):
                logger.info("remember: dropping invalid entity link %s/%s", related_table, related_id)
                related_table, related_id = None, None
        row = memory_repo.insert_memory(
            session,
            content=content,
            embedding=vector,
            occurred_at=when,
            source=source,
            salience=salience,
            created_at=now,
            related_table=related_table,
            related_id=related_id,
        )
        self._ask_after(session, row.id, op, op.ask_after, now)
        report.inserted.append(row.id)
        return None
