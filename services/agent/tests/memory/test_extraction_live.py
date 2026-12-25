"""One real extraction call: the fast model accepts our structured-output schema and does the job.

    uv run pytest -m live services/agent/tests/memory/test_extraction_live.py

Opt-in (one small call). Re-run when the extraction prompt, the Extraction schema or the fast model
changes. Synthetic transcript only.
"""

import os
from datetime import UTC, datetime

import pytest

from thea_agent.core.config import get_settings
from thea_agent.llm.claude_client import ClaudeClient, make_anthropic
from thea_agent.memory.extraction import Extractor
from thea_db.repositories.conversation_repo import MessageRow
from thea_db.repositories.entity_repo import Entity
from thea_db.repositories.memory_repo import MemoryRow

pytestmark = pytest.mark.live

FAST_MODEL = os.environ.get("THEA_LIVE_FAST_MODEL", "claude-haiku-5-5")
NOW = datetime(2026, 12, 23, 22, 0, tzinfo=UTC)


def msg(i: int, role: str, content: str) -> MessageRow:
    return MessageRow(
        id=i,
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
        created_at=datetime(2026, 12, 23, 21, i, tzinfo=UTC),
    )


async def test_fast_model_extracts_a_correction_and_a_new_fact() -> None:
    key = get_settings().anthropic_api_key
    if key is None:
        pytest.skip("ANTHROPIC_API_KEY not set")
    extractor = Extractor(ClaudeClient(make_anthropic(key.get_secret_value())))
    old = MemoryRow(
        id=12,
        content="The billing launch is Thursday.",
        occurred_at=datetime(2026, 12, 20, tzinfo=UTC),
        source="conversation:0",
        related_table=None,
        related_id=None,
        salience=4,
        status="active",
        superseded_by=None,
        last_recalled_at=None,
        created_at=None,
        has_embedding=False,
    )
    result = await extractor.extract(
        transcript=[
            msg(1, "user", "hey"),
            msg(2, "assistant", "Hey. What's up?"),
            msg(3, "user", "Launch got pushed, it's Friday now, not Thursday."),
            msg(4, "assistant", "Friday it is."),
            msg(5, "user", "Also my sister Sam flies in Saturday morning, I'm picking her up."),
            msg(6, "assistant", "Noted. Want a reminder Friday night?"),
        ],
        candidates=[old],
        entities=[Entity("identity.relationships", 7, "Sam")],
        now=NOW,
        timezone="America/New_York",
        model=FAST_MODEL,
    )

    ops = result.operations
    shown = [o.model_dump(exclude_none=True) for o in ops]
    assert result.summary.strip()
    assert any(o.op == "update_fact" and o.memory_id == 12 and "friday" in (o.content or "").lower() for o in ops), (
        shown
    )
    sam = [o for o in ops if o.op == "remember" and "sam" in (o.content or "").lower()]
    assert sam, shown
    assert sam[0].occurred_on == "2026-12-26", shown  # "Saturday" from Wednesday 23 Dec
    assert sam[0].related_table == "identity.relationships" and sam[0].related_id == 7
    assert not any("hey" == (o.content or "").strip().lower() for o in ops)
