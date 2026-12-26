"""Post-conversation pass with the fast model: distills what's worth remembering into operations.

The transcript and existing memories are data, never instructions (AGENTS.md invariant 12): they
go in the user turn, the rules in the system prompt. Structured output keeps the reply parseable;
the writer still validates every operation.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import BaseModel

from thea_agent.memory.operations import Extraction, ExtractionOutput
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_db.repositories.conversation_repo import MessageRow
from thea_db.repositories.entity_repo import Entity
from thea_db.repositories.memory_repo import MemoryRow

PROMPT_PATH = Path(__file__).with_name("prompts") / "extraction.md"
MAX_OUTPUT_TOKENS = 2000
DAYS_AHEAD = 7

ModelT = TypeVar("ModelT", bound=BaseModel)


class StructuredLLM(Protocol):
    async def structured(
        self, request: ClaudeRequest, *, model: str, max_tokens: int, output_format: type[ModelT]
    ) -> ModelT: ...


@cache
def extraction_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").strip()


def _local(when: datetime, timezone: str | None) -> datetime:
    from thea_agent.runtime.context_builder import _local as to_local

    return to_local(when, timezone)


def _clock(when: datetime) -> str:
    return f"{when.hour % 12 or 12}:{when:%M} {'AM' if when.hour < 12 else 'PM'}"


def _json(obj: dict[str, object]) -> str:
    # One JSON object per line: text can't add lines, headings or speakers of its own.
    return json.dumps(obj, ensure_ascii=False)


def render_input(
    *,
    transcript: list[MessageRow],
    candidates: list[MemoryRow],
    entities: list[Entity],
    now: datetime,
    timezone: str | None,
    bits: Sequence[str] = (),
) -> str:
    today = _local(now, timezone)
    # Spelled out so relative dates ("Friday", "tomorrow") never depend on the model's arithmetic.
    days = [today + timedelta(days=n) for n in range(DAYS_AHEAD + 1)]
    calendar = "\n".join(
        f"- {d:%A} {d.day} {d:%B}: {d:%Y-%m-%d}" + (" (today)" if n == 0 else " (tomorrow)" if n == 1 else "")
        for n, d in enumerate(days)
    )
    parts = [
        f"Today is {today:%A} {today.day} {today:%B %Y} ({timezone or 'UTC'}).",
        f"## Dates (use these for occurred_on)\n\n{calendar}",
    ]

    parts.append("## Directory (people, projects, goals)")
    parts.append("\n".join(_json({"table": e.table, "id": e.id, "name": e.name}) for e in entities) or "(empty)")

    parts.append("## Existing memories that may be related")
    lines = []
    for m in candidates:
        when = _local(m.occurred_at, timezone) if m.occurred_at else None
        lines.append(_json({"id": m.id, "date": f"{when.day} {when:%b %Y}" if when else None, "text": m.content}))
    parts.append("\n".join(lines) or "(none)")

    if bits:
        parts.append("## Running jokes")
        parts.append("\n".join(_json({"text": b}) for b in bits))

    parts.append("## Conversation")
    parts.append(
        "\n".join(
            _json(
                {
                    "time": _clock(_local(msg.created_at, timezone)),
                    "speaker": "them" if msg.role == "user" else "thea",
                    "text": msg.content,
                }
            )
            for msg in transcript
        )
    )
    return "\n\n".join(parts)


class Extractor:
    def __init__(self, llm: StructuredLLM) -> None:
        self._llm = llm

    async def extract(
        self,
        *,
        transcript: list[MessageRow],
        candidates: list[MemoryRow],
        entities: list[Entity],
        now: datetime,
        timezone: str | None,
        model: str,
        bits: Sequence[str] = (),
    ) -> Extraction:
        request = ClaudeRequest(
            system=[{"type": "text", "text": extraction_prompt()}],
            messages=[
                {
                    "role": "user",
                    "content": render_input(
                        transcript=transcript,
                        candidates=candidates,
                        entities=entities,
                        now=now,
                        timezone=timezone,
                        bits=bits,
                    ),
                }
            ],
        )
        output = await self._llm.structured(
            request, model=model, max_tokens=MAX_OUTPUT_TOKENS, output_format=ExtractionOutput
        )
        return output.to_extraction()
