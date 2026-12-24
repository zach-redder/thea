"""Nightly memory upkeep (docs/memory.md): backfill vectors missed during outages, fold near-duplicates.

Per-write dedupe catches most repeats; this catches the rest. Those are pairs written while Voyage
was down, and paraphrases that drifted together across conversations. Bounded per run so a large
backlog spreads over several nights instead of one long job.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.memory.writer import Embedder, EmbeddingUnavailable
from thea_db.db import transaction
from thea_db.repositories import memory_repo
from thea_db.repositories.memory_repo import MemoryRow

logger = logging.getLogger(__name__)

# Stricter than per-write dedupe (0.90): merging two stored memories is unattended, so be sure.
MERGE_SIMILARITY = 0.92
BACKFILL_BATCH = 64
MAX_BACKFILL_BATCHES = 20
MAX_MERGES = 200


@dataclass(frozen=True)
class ConsolidationReport:
    embedded: int
    merged: int


def _keeper(a: MemoryRow, b: MemoryRow) -> tuple[MemoryRow, MemoryRow]:
    """(keep, fold): the more salient memory stays; on a tie, the newer wording."""
    if (a.salience or 0) != (b.salience or 0):
        return (a, b) if (a.salience or 0) > (b.salience or 0) else (b, a)
    return (b, a) if b.id > a.id else (a, b)


class Consolidator:
    def __init__(self, session_factory: sessionmaker[Session], embedder: Embedder | None) -> None:
        self._factory = session_factory
        self._embedder = embedder

    async def _backfill(self) -> int:
        if self._embedder is None:
            return 0
        done = 0
        for _ in range(MAX_BACKFILL_BATCHES):

            def missing() -> list[MemoryRow]:
                with transaction(self._factory) as session:
                    return memory_repo.missing_embeddings(session, limit=BACKFILL_BATCH)

            batch = await asyncio.to_thread(missing)
            if not batch:
                break
            try:
                vectors = await self._embedder.embed_documents([m.content for m in batch])
            except EmbeddingUnavailable as err:
                logger.warning("consolidation: embedding unavailable (%s); backfill waits for tomorrow", err)
                break

            def store(pairs: list[tuple[int, list[float]]]) -> None:
                with transaction(self._factory) as session:
                    for memory_id, vector in pairs:
                        memory_repo.set_embedding(session, memory_id, vector)

            await asyncio.to_thread(store, [(m.id, v) for m, v in zip(batch, vectors, strict=True)])
            done += len(batch)
            if len(batch) < BACKFILL_BATCH:
                break
        return done

    def _merge(self, now: datetime) -> int:
        merged = 0
        with transaction(self._factory) as session:
            folded: set[int] = set()
            for pair in memory_repo.near_duplicate_pairs(session, threshold=MERGE_SIMILARITY, limit=MAX_MERGES):
                if pair.first.id in folded or pair.second.id in folded:
                    continue  # one side already folded this run; the next run sees the result
                keep, fold = _keeper(pair.first, pair.second)
                dates = [d for d in (keep.occurred_at, fold.occurred_at) if d is not None]
                memory_repo.merge_into(
                    session,
                    keep.id,
                    salience=max(keep.salience or 0, fold.salience or 0) or 3,
                    occurred_at=max(dates) if dates else now,
                )
                memory_repo.supersede(session, fold.id, keep.id)
                folded.add(fold.id)
                merged += 1
        return merged

    async def run(self, *, now: datetime) -> ConsolidationReport:
        embedded = await self._backfill()
        merged = await asyncio.to_thread(self._merge, now)
        logger.info("consolidation at %s: %s embedded, %s merged", now.isoformat(), embedded, merged)
        return ConsolidationReport(embedded=embedded, merged=merged)
