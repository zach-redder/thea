"""The post-conversation pass: transcript in, validated operations out (LLM faked)."""

from datetime import UTC, datetime
from typing import Any

import pytest

from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import Extractor
from thea_agent.memory.operations import Extraction, MemoryOp
from thea_db.repositories.conversation_repo import MessageRow
from thea_db.repositories.entity_repo import Entity
from thea_db.repositories.memory_repo import MemoryRow

NOW = datetime(2026, 12, 23, 22, 0, tzinfo=UTC)


def message(role: str, content: str, minute: int) -> MessageRow:
    return MessageRow(
        id=minute,
        conversation_id=1,
        role=role,
        content=content,
        channel="web",
        model=None,
        tokens_in=None,
        tokens_out=None,
        cache_read_tokens=None,
        cache_write_tokens=None,
        latency_ms=None,
        created_at=datetime(2026, 12, 23, 21, minute, tzinfo=UTC),
    )


def memory(memory_id: int, content: str) -> MemoryRow:
    return MemoryRow(
        id=memory_id,
        content=content,
        occurred_at=datetime(2026, 12, 1, 17, 0, tzinfo=UTC),
        source="conversation:0",
        related_table=None,
        related_id=None,
        salience=3,
        status="active",
        superseded_by=None,
        last_recalled_at=None,
        created_at=None,
        has_embedding=True,
    )


class FakeStructured:
    def __init__(self, result: Extraction | Exception) -> None:
        self.result = result
        self.calls: list[tuple[Any, dict[str, Any]]] = []

    async def structured(self, request: Any, **kwargs: Any) -> Any:
        self.calls.append((request, kwargs))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


async def test_extract_sends_transcript_memories_and_entities_with_ids() -> None:
    wanted = Extraction(
        summary="Moved the launch and planned Maya's pickup.",
        operations=[
            MemoryOp(op="update_fact", memory_id=12, content="The billing launch moved to Friday.", salience=4)
        ],
    )
    llm = FakeStructured(wanted)
    result = await Extractor(llm).extract(
        transcript=[message("user", "Launch is Friday now, not Thursday.", 5), message("assistant", "Got it.", 6)],
        candidates=[memory(12, "The billing launch is Thursday.")],
        entities=[Entity("identity.relationships", 7, "Maya")],
        now=NOW,
        timezone="America/New_York",
        model="model-small",
    )

    assert result == wanted
    request, kwargs = llm.calls[0]
    assert (kwargs["model"], kwargs["output_format"]) == ("model-small", Extraction)
    assert "Never store" in request.system[0]["text"]  # the rules live in the system prompt
    body = request.messages[0]["content"]
    assert "#12 (1 Dec 2026) The billing launch is Thursday." in body
    assert "identity.relationships#7: Maya" in body
    assert "[4:05 PM] Zach: Launch is Friday now, not Thursday." not in body  # no invented names
    assert "[4:05 PM] Them: Launch is Friday now, not Thursday." in body
    assert "[4:06 PM] THEA: Got it." in body
    assert "Today is Wednesday 23 December 2026" in body


async def test_extract_propagates_model_unavailability() -> None:
    with pytest.raises(LLMUnavailable):
        await Extractor(FakeStructured(LLMUnavailable("down"))).extract(
            transcript=[message("user", "hi", 1)], candidates=[], entities=[], now=NOW, timezone=None, model="m"
        )
