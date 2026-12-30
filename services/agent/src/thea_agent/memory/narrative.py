"""The narrative layer (docs/memory.md): a nightly refresh of the living part of identity.context.

THEA updates only current_headspace, current_focus, current_challenges and energy_level, and only on
nights when new memories arrived. Zach's own fields (tone, life stage, living situation, ...) are
never sent to the model and never written. The result sits in the cached system prompt, so the
output is flattened and capped like recalled memories are.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime.context_builder import ClaudeRequest, clean_memory_text
from thea_db.db import transaction
from thea_db.repositories import config_repo, memory_repo, profile_context_repo
from thea_db.repositories.config_repo import ConfigSnapshot
from thea_db.repositories.memory_repo import MemoryRow

logger = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).with_name("prompts") / "narrative.md"
EVIDENCE_WINDOW = timedelta(days=14)
NEW_SINCE = timedelta(days=1)  # runs nightly: only nights with something new cost a call
MAX_EVIDENCE = 40
MAX_OUTPUT_TOKENS = 800
MAX_FIELD_CHARS = 300
MAX_LIST_ITEMS = 5
MAX_ITEM_CHARS = 120


class NarrativeOutput(BaseModel):
    changed: bool = Field(description="False if the current picture still holds")
    current_headspace: str | None = Field(default=None, description="One or two plain sentences")
    current_focus: list[str] = Field(default_factory=list, description="Up to five short phrases")
    current_challenges: list[str] = Field(default_factory=list, description="Up to five short phrases")
    energy_level: str | None = Field(default=None, description="One or two words")


@dataclass(frozen=True)
class NarrativeReport:
    updated: bool
    skipped: str | None = None  # privacy_mode, no_new_memories, no_model, unavailable, evidence_changed


@dataclass(frozen=True)
class _Evidence:
    config: ConfigSnapshot | None
    current: dict[str, Any]
    memories: list[MemoryRow]


@cache
def narrative_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").strip()


def _line(text: str | None, limit: int) -> str | None:
    cleaned = clean_memory_text(text or "")[:limit].strip()
    return cleaned or None


def _items(values: list[str]) -> list[str]:
    cleaned = [_line(v, MAX_ITEM_CHARS) for v in values]
    return [v for v in cleaned if v][:MAX_LIST_ITEMS]


def render_input(current: dict[str, Any], memories: list[MemoryRow], now: datetime) -> str:
    def when(m: MemoryRow) -> str | None:
        at = m.occurred_at or m.created_at
        return at.date().isoformat() if at else None

    lines = "\n".join(json.dumps({"date": when(m), "memory": m.content}, ensure_ascii=False) for m in memories)
    return (
        f"Today is {now.date().isoformat()}.\n\n"
        f"## The picture today\n\n{json.dumps(current, ensure_ascii=False, default=str)}\n\n"
        f"## Recent memories, newest first\n\n{lines}"
    )


class NarrativeRefresher:
    def __init__(self, session_factory: sessionmaker[Session], llm: StructuredLLM) -> None:
        self._factory = session_factory
        self._llm = llm

    def _evidence(self, now: datetime) -> _Evidence:
        with transaction(self._factory) as session:
            return _Evidence(
                config=config_repo.get_config(session),
                current=profile_context_repo.get_living_context(session),
                memories=memory_repo.created_since(session, now - EVIDENCE_WINDOW, limit=MAX_EVIDENCE),
            )

    async def run(self, *, now: datetime) -> NarrativeReport:
        ev = await asyncio.to_thread(self._evidence, now)
        if ev.config is not None and ev.config.privacy_mode:
            return NarrativeReport(False, "privacy_mode")
        fresh = any(m.created_at is not None and m.created_at >= now - NEW_SINCE for m in ev.memories)
        empty = all(v in (None, []) for v in ev.current.values())  # never built, or cleared by a forget
        if not ev.memories or not (fresh or empty):
            return NarrativeReport(False, "no_new_memories")
        model = (ev.config.fast_model or ev.config.default_model) if ev.config else None
        if model is None:
            return NarrativeReport(False, "no_model")

        request = ClaudeRequest(
            system=[{"type": "text", "text": narrative_prompt()}],
            messages=[{"role": "user", "content": render_input(ev.current, ev.memories, now)}],
        )
        try:
            out = await self._llm.structured(
                request, model=model, max_tokens=MAX_OUTPUT_TOKENS, output_format=NarrativeOutput
            )
        except LLMUnavailable as err:
            logger.warning("narrative refresh skipped: model unavailable (%s)", type(err).__name__)
            return NarrativeReport(False, "unavailable")
        if not out.changed:
            return NarrativeReport(False)

        values = {
            "current_headspace": _line(out.current_headspace, MAX_FIELD_CHARS),
            "current_focus": _items(out.current_focus),
            "current_challenges": _items(out.current_challenges),
            "energy_level": _line(out.energy_level, MAX_ITEM_CHARS),
        }

        evidence = [m.id for m in ev.memories]

        def write() -> str | None:
            with transaction(self._factory) as session:
                current = config_repo.get_config(session)
                if current is not None and current.privacy_mode:  # switched on while the model ran
                    return "privacy_mode"
                # Same lock order as forget/delete (memories, then context), so neither can slip between.
                still = memory_repo.by_ids(session, evidence, lock=True)
                if len(still) != len(evidence) or any(m.status != memory_repo.ACTIVE for m in still):
                    return "evidence_changed"  # forgotten or corrected mid-run: rebuild another night
                if profile_context_repo.get_living_context(session, lock=True) != ev.current:
                    return "evidence_changed"  # cleared by a forget (or edited) while the model ran
                profile_context_repo.set_living_context(session, values, now=now)
                return None

        skipped = await asyncio.to_thread(write)
        return NarrativeReport(skipped is None, skipped)
