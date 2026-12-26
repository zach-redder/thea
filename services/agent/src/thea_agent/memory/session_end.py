"""Closing a conversation: distill it into memories, then mark it ended (docs/memory.md).

Runs when a conversation has been idle past the continuity window (scheduler sweep) or on
POST /api/v1/sessions/end. If the model is unreachable the conversation stays open and the next
sweep retries, so nothing said is lost to an outage.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import Extractor
from thea_agent.memory.retrieval import Retriever
from thea_agent.memory.writer import MemoryWriter, WriteReport
from thea_agent.runtime import humor
from thea_agent.runtime.context_builder import clean_memory_text
from thea_agent.runtime.loop import CONTINUITY_WINDOW
from thea_db.db import transaction
from thea_db.repositories import config_repo, conversation_repo, entity_repo
from thea_db.repositories.config_repo import ConfigSnapshot
from thea_db.repositories.conversation_repo import MessageRow
from thea_db.repositories.entity_repo import Entity
from thea_db.session_store import SessionStore

logger = logging.getLogger(__name__)

CANDIDATE_LIMIT = 15
# After this many failed passes the conversation closes unremembered: a permanent failure (bad
# schema, retired model) must not cost an API call every sweep forever.
MAX_EXTRACTION_ATTEMPTS = 3
# Enough of what they said to find related memories, without embedding a novel.
CANDIDATE_QUERY_CHARS = 4000


@dataclass(frozen=True)
class CloseResult:
    conversation_id: int
    summary: str | None
    report: WriteReport | None
    skipped: str | None = None  # why nothing was extracted: "empty", "privacy_mode", "extraction_failed"


@dataclass(frozen=True)
class _Loaded:
    messages: list[MessageRow]
    config: ConfigSnapshot | None
    entities: list[Entity]
    private: bool
    bits: tuple[str, ...] = ()


class SessionCloser:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        store: SessionStore,
        extractor: Extractor,
        writer: MemoryWriter,
        retriever: Retriever,
    ) -> None:
        self._factory = session_factory
        self._store = store
        self._extractor = extractor
        self._writer = writer
        self._retriever = retriever

    def _load(self, conversation_id: int) -> _Loaded | None:
        with transaction(self._factory) as session:
            convo = conversation_repo.get_conversation(session, conversation_id)
            if convo is None or convo.ended_at is not None:
                return None
            return _Loaded(
                private=convo.private,
                messages=conversation_repo.list_messages(session, conversation_id),
                config=config_repo.get_config(session),
                entities=entity_repo.directory(session),
                bits=humor.bits(session),
            )

    def _end(self, conversation_id: int, now: datetime, summary: str | None) -> None:
        with transaction(self._factory) as session:
            conversation_repo.end_conversation(session, conversation_id, ended_at=now, summary=summary)

    async def _forget_current(self, conversation_id: int) -> None:
        if await self._store.current_session() == conversation_id:
            await self._store.clear_current()

    async def close(self, conversation_id: int, *, now: datetime) -> CloseResult | None:
        """Distill and end one conversation. None if it's unknown, already ended, or must wait for a retry."""
        loaded = await asyncio.to_thread(self._load, conversation_id)
        if loaded is None:
            return None
        skipped = None
        if not any(m.role == "user" for m in loaded.messages):
            skipped = "empty"
        elif loaded.private or (loaded.config is not None and loaded.config.privacy_mode):
            # On for any turn of this conversation (marked with the message), or on right now.
            skipped = "privacy_mode"
        if skipped:
            await asyncio.to_thread(self._end, conversation_id, now, None)
            await self._forget_current(conversation_id)
            return CloseResult(conversation_id, None, None, skipped)

        config = loaded.config
        model = config.fast_model or config.default_model if config else None
        if model is None:
            logger.warning("conversation %s left open: no model configured in thea.config", conversation_id)
            return None

        said = "\n".join(m.content for m in loaded.messages if m.role == "user")[:CANDIDATE_QUERY_CHARS]
        try:
            candidates = await self._retriever.candidates(said, limit=CANDIDATE_LIMIT)
            extraction = await self._extractor.extract(
                transcript=loaded.messages,
                candidates=candidates,
                entities=loaded.entities,
                now=now,
                timezone=config.timezone if config else None,
                model=model,
                bits=loaded.bits,
            )
        except LLMUnavailable as err:
            failures = await self._store.record_extraction_failure(conversation_id)
            if failures < MAX_EXTRACTION_ATTEMPTS:
                logger.warning(
                    "conversation %s left open for retry (%s/%s): extraction unavailable (%s)",
                    conversation_id,
                    failures,
                    MAX_EXTRACTION_ATTEMPTS,
                    err,
                )
                return None
            logger.error(
                "conversation %s closed without memories after %s failed extraction attempts (%s)",
                conversation_id,
                failures,
                err,
            )
            await asyncio.to_thread(self._end, conversation_id, now, None)
            await self._forget_current(conversation_id)
            return CloseResult(conversation_id, None, None, "extraction_failed")

        embeddings = await self._writer.embed(extraction.operations)
        summary = clean_memory_text(extraction.summary) or None
        last_said = loaded.messages[-1].created_at

        allowed = {m.id for m in candidates}

        def write() -> WriteReport | str | None:
            with transaction(self._factory) as session:
                convo = conversation_repo.get_conversation(session, conversation_id)
                if convo is None or convo.ended_at is not None:  # closed concurrently (sweep vs. explicit end)
                    return None
                current = config_repo.get_config(session)
                if convo.private or (current is not None and current.privacy_mode):  # changed while the model ran
                    conversation_repo.end_conversation(session, conversation_id, ended_at=now)
                    return "privacy_mode"
                report = self._writer.apply(
                    session,
                    extraction.operations,
                    embeddings,
                    source=f"conversation:{conversation_id}",
                    occurred_at=last_said,
                    now=now,
                    allowed_ids=allowed,
                )
                humor.learn(session, extraction.jokes, now)
                conversation_repo.end_conversation(session, conversation_id, ended_at=now, summary=summary)
                return report

        report = await asyncio.to_thread(write)
        if report is None:
            return None
        await self._forget_current(conversation_id)
        if isinstance(report, str):
            return CloseResult(conversation_id, None, None, report)
        logger.info(
            "closed conversation %s: %s inserted, %s merged, %s superseded, %s forgotten, %s dropped",
            conversation_id,
            len(report.inserted),
            len(report.merged),
            len(report.superseded),
            len(report.forgotten),
            len(report.dropped),
        )
        return CloseResult(conversation_id, summary, report)

    async def sweep(self, *, now: datetime) -> list[CloseResult]:
        """Close every conversation idle past the continuity window. One failure doesn't stop the rest.

        In private mode it waits: closing now would forget ordinary conversations from before it.
        """

        def idle() -> list[int]:
            with transaction(self._factory) as session:
                config = config_repo.get_config(session)
                if config is not None and config.privacy_mode:
                    return []
                return conversation_repo.idle_conversations(session, now=now, idle=CONTINUITY_WINDOW)

        results = []
        for conversation_id in await asyncio.to_thread(idle):
            try:
                result = await self.close(conversation_id, now=now)
            except Exception as err:  # keep sweeping; type only, since errors can carry message text
                logger.warning("closing conversation %s failed (%s)", conversation_id, type(err).__name__)
                continue
            if result is not None:
                results.append(result)
        return results
