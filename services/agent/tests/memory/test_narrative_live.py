"""One real narrative call: the fast model accepts the schema and only changes what the evidence supports.

    uv run pytest -m live services/agent/tests/memory/test_narrative_live.py

Opt-in (one small call). Re-run when the narrative prompt, NarrativeOutput or the fast model changes.
Synthetic memories only.
"""

import os
from datetime import UTC, datetime, timedelta

import pytest

from thea_agent.core.config import get_settings
from thea_agent.llm.claude_client import ClaudeClient, make_anthropic
from thea_agent.memory.narrative import MAX_OUTPUT_TOKENS, NarrativeOutput, narrative_prompt, render_input
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_db.repositories.memory_repo import MemoryRow

pytestmark = pytest.mark.live

FAST_MODEL = os.environ.get("THEA_LIVE_FAST_MODEL", "claude-haiku-4-5")
NOW = datetime(2026, 12, 24, 8, 30, tzinfo=UTC)


def memory(i: int, content: str, days_ago: int) -> MemoryRow:
    at = NOW - timedelta(days=days_ago)
    return MemoryRow(
        id=i,
        content=content,
        occurred_at=at,
        source="conversation:1",
        related_table=None,
        related_id=None,
        salience=3,
        status="active",
        superseded_by=None,
        last_recalled_at=None,
        created_at=at,
        has_embedding=False,
    )


async def test_new_chapter_is_picked_up_and_finished_work_dropped() -> None:
    key = get_settings().anthropic_api_key
    if key is None:
        pytest.skip("ANTHROPIC_API_KEY not set")
    current = {
        "current_headspace": "Settling into the new job.",
        "current_focus": ["onboarding at work", "moving apartments"],
        "current_challenges": ["packing"],
        "energy_level": "steady",
    }
    memories = [
        memory(1, "Finished the move; the new apartment is fully unpacked.", 0),
        memory(2, "Signed up for a half marathon in April and started training four days a week.", 1),
        memory(3, "Training runs are leaving them tired in the evenings.", 0),
    ]
    request = ClaudeRequest(
        system=[{"type": "text", "text": narrative_prompt()}],
        messages=[{"role": "user", "content": render_input(current, memories, NOW)}],
    )
    client = ClaudeClient(make_anthropic(key.get_secret_value()))
    out = await client.structured(
        request, model=FAST_MODEL, max_tokens=MAX_OUTPUT_TOKENS, output_format=NarrativeOutput
    )
    shown = out.model_dump()
    assert out.changed, shown
    focus = " ".join(out.current_focus).lower()
    assert "marathon" in focus or "running" in focus or "training" in focus, shown
    assert not any("mov" in f.lower() for f in out.current_focus), shown
    assert not any("pack" in c.lower() for c in out.current_challenges), shown
    assert 1 <= len(out.current_focus) <= 5, shown
