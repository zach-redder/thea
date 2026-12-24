"""What she remembers for a turn: semantic + keyword + entity-linked recall, ranked (docs/memory.md).

Recall sits on the critical path of every reply, so it's bounded: small talk skips it, the query
embedding gets a short budget (past it, keyword and entity matches carry the turn), and the
database work runs in a thread alongside the embedding call.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.memory.writer import Embedder, EmbeddingUnavailable
from thea_db.db import transaction
from thea_db.repositories import entity_repo, memory_repo
from thea_db.repositories.memory_repo import MemoryRow

logger = logging.getLogger(__name__)

RECALL_LIMIT = 6
CANDIDATE_POOL = 20
# A query embedding slower than this is abandoned for the turn (keyword/entity recall still runs).
QUERY_BUDGET_S = 0.4
CANDIDATE_BUDGET_S = 5.0  # extraction runs off the critical path, so it can wait longer
# Scoring (docs/memory.md): relevance x recency x salience, + a boost for named entities.
SEMANTIC_MIN = 0.35  # below this, a vector match is noise
KEYWORD_BASE = 0.45  # a stemmed word match is a solid signal on its own
ENTITY_BASE = 0.35  # linked to a named entity, with no other match
ENTITY_BOOST = 0.15
RECENCY_HALF_LIFE_DAYS = 180.0
MIN_SCORE = 0.2

_SMALL_TALK = re.compile(
    r"^\s*(hey|hi|hello|yo|sup|thanks|thank you|thx|ty|ok|okay|k|cool|nice|great|awesome|lol|haha|yes|yeah|yep"
    r"|no|nope|bye|later|good (morning|night|evening|afternoon)|morning|night)"
    r"(\s+(thea|there|again))?[\s!.,?]*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Recalled:
    memory: MemoryRow
    score: float


def is_small_talk(text: str) -> bool:
    return bool(_SMALL_TALK.match(text))


def _recency(memory: MemoryRow, now: datetime) -> float:
    when = memory.occurred_at or memory.created_at or now
    age_days = max((now - when).total_seconds() / 86400, 0.0)
    return 0.5 + 0.5 * float(0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS))


def _salience(memory: MemoryRow) -> float:
    return 0.6 + 0.1 * (memory.salience or 3)


def _named(text: str, entities: list[entity_repo.Entity]) -> list[tuple[str, int]]:
    """Entities mentioned in the message: the full name, or a person's first name."""
    lowered = text.lower()
    found = []
    for e in entities:
        names = {e.name.lower()}
        if e.table == "identity.relationships":
            names.add(e.name.split()[0].lower())
        if any(len(n) >= 3 and re.search(rf"\b{re.escape(n)}\b", lowered) for n in names):
            found.append((e.table, e.id))
    return found


class Retriever:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        embedder: Embedder | None,
        *,
        budget_s: float = QUERY_BUDGET_S,
    ) -> None:
        self._factory = session_factory
        self._embedder = embedder
        self._budget_s = budget_s

    async def _query_vector(self, text: str, budget_s: float) -> list[float] | None:
        if self._embedder is None:
            return None
        try:
            return await asyncio.wait_for(self._embedder.embed_query(text), timeout=budget_s)
        except TimeoutError:
            logger.info("query embedding exceeded %.0f ms; recalling by keyword", budget_s * 1000)
        except EmbeddingUnavailable as err:
            logger.warning("query embedding unavailable (%s); recalling by keyword", err)
        return None

    def _lexical(
        self, text: str, *, with_entities: bool, shared: bool | None = None
    ) -> tuple[list[memory_repo.Scored], list[MemoryRow], set[int]]:
        with transaction(self._factory) as session:
            keyword = memory_repo.keyword(session, text, limit=CANDIDATE_POOL, shared=shared)
            if not with_entities:
                return keyword, [], set()
            refs = _named(text, entity_repo.directory(session))
            linked = memory_repo.linked(session, refs, limit=CANDIDATE_POOL)
            return keyword, linked, {m.id for m in linked}

    def _semantic(self, vector: list[float] | None, *, shared: bool | None = None) -> list[memory_repo.Scored]:
        if vector is None:
            return []
        with transaction(self._factory) as session:
            return memory_repo.nearest(session, vector, limit=CANDIDATE_POOL, shared=shared)

    async def recall(self, text: str, *, now: datetime, limit: int = RECALL_LIMIT) -> list[Recalled]:
        """Best memories for this message, best first. Empty for small talk."""
        if is_small_talk(text):
            return []
        vector, (keyword, linked, linked_ids) = await asyncio.gather(
            self._query_vector(text, self._budget_s),
            asyncio.to_thread(self._lexical, text, with_entities=True),
        )
        semantic = await asyncio.to_thread(self._semantic, vector)

        relevance: dict[int, float] = {}
        rows: dict[int, MemoryRow] = {}
        for hit in semantic:
            if hit.score >= SEMANTIC_MIN:
                rows[hit.memory.id] = hit.memory
                relevance[hit.memory.id] = max(relevance.get(hit.memory.id, 0.0), hit.score)
        for hit in keyword:
            rows[hit.memory.id] = hit.memory
            relevance[hit.memory.id] = max(relevance.get(hit.memory.id, 0.0), min(KEYWORD_BASE + hit.score, 1.0))
        for memory in linked:
            rows[memory.id] = memory
            relevance[memory.id] = max(relevance.get(memory.id, 0.0), ENTITY_BASE)

        scored = []
        for memory_id, memory in rows.items():
            score = relevance[memory_id] * _recency(memory, now) * _salience(memory)
            if memory_id in linked_ids:
                score += ENTITY_BOOST
            if score >= MIN_SCORE:
                scored.append(Recalled(memory, round(score, 4)))
        scored.sort(key=lambda r: (-r.score, r.memory.id))
        return scored[:limit]

    async def candidates(self, text: str, *, limit: int) -> list[MemoryRow]:
        """Existing memories related to `text` (a transcript), for the extraction pass to update or forget.

        Shared text is left out: rewritten here, other people's words would come back as her own note.
        """
        vector, (keyword, _, _) = await asyncio.gather(
            self._query_vector(text, CANDIDATE_BUDGET_S),
            asyncio.to_thread(self._lexical, text, with_entities=False, shared=False),
        )
        semantic = await asyncio.to_thread(self._semantic, vector, shared=False)
        best: dict[int, tuple[float, MemoryRow]] = {}
        for hit in [*semantic, *keyword]:
            if hit.memory.id not in best or hit.score > best[hit.memory.id][0]:
                best[hit.memory.id] = (hit.score, hit.memory)
        ranked = sorted(best.values(), key=lambda pair: (-pair[0], pair[1].id))
        return [memory for _, memory in ranked[:limit]]
