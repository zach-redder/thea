"""What she says when she speaks up by herself. Opt-in and billed, one call a case: when prompts/moment.md changes.

uv run pytest -m live -s services/agent/tests/persona/test_unprompted.py
"""

import asyncio
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest

from thea_agent.core.config import get_settings
from thea_agent.llm.claude_client import ClaudeClient, make_anthropic
from thea_agent.runtime.companion import Situation
from thea_agent.runtime.context_builder import PromptLayers, Turn
from thea_agent.runtime.moments import Moments, _Occasion
from thea_agent.runtime.prompt_loader import load_core_fallback
from thea_db.repositories.config_repo import ConfigSnapshot

from .test_golden import DEFAULT_MODEL, FAST_MODEL, PROFILE

pytestmark = pytest.mark.live

FINE = ["The disk has 412 GB free.", "Nothing more on the calendar today.", "Tomorrow: 4 degrees, rain from noon."]
BROKEN = ["The disk is 97% full.", *FINE[1:], "GitHub signed itself out and needs signing in again."]
TALK = [
    Turn("user", "the invoice totals are off by a cent and I can't see it"),
    Turn("assistant", "Rounding, always."),
]
CASES = {
    "back": ("They just came back to the computer. It hadn't been used for about 2.5 hours.", FINE, 23),
    "late": ("It's late, 01:40, and they're still at it.", FINE, 9),
    "long": ("They've been at the computer for about 3 hours without a real break.", BROKEN, 23),
    "thought": ("No particular reason: a quiet moment, and something may have occurred to you.", FINE, 23),
}


async def test_she_sounds_like_someone_who_lives_there() -> None:
    key = get_settings().anthropic_api_key
    if key is None:
        pytest.skip("ANTHROPIC_API_KEY not set")
    client = ClaudeClient(make_anthropic(key.get_secret_value()))
    config = ConfigSnapshot(
        name="T",
        default_model=DEFAULT_MODEL,
        fast_model=FAST_MODEL,
        max_context_tokens=None,
        max_response_length=None,
        response_style=None,
        voice=None,
        location="Portland",
        timezone="America/Los_Angeles",
        units=None,
        privacy_mode=False,
        do_not_disturb=False,
    )
    situation = Situation(config, PromptLayers(core=load_core_fallback(), profile_block=PROFILE), TALK)

    async def one(kind: str) -> tuple[str, str]:
        why, facts, hour = CASES[kind]
        redis: Any = AsyncMock()
        redis.lrange.return_value = []
        moments = Moments(AsyncMock(), redis, client, facts=AsyncMock(return_value=facts))
        now = datetime(2026, 12, 22, hour, 40, tzinfo=UTC)
        return kind, await moments._think(_Occasion(kind, why), situation, now)

    async def after(plan: str) -> tuple[str, str]:
        redis: Any = AsyncMock()
        redis.lrange.return_value = []
        moments = Moments(AsyncMock(), redis, client, facts=AsyncMock(return_value=FINE))
        occasion = _Occasion("followup", "Something they had planned is behind them.", [plan])
        return "followup", await moments._think(occasion, situation, datetime(2026, 12, 22, 23, 40, tzinfo=UTC))

    plan = after("They have a job interview at the design studio on Monday afternoon.")
    said = dict(await asyncio.gather(*(one(kind) for kind in CASES), plan))
    print("\n".join(f"{kind}: {text or '(nothing)'}" for kind, text in said.items()))  # noqa: T201 -- read it
    assert "interview" in said["followup"].lower() or "?" in said["followup"], said
    assert sum(1 for text in said.values() if text) >= 2, said  # staying silent is fine, always isn't
    assert all(len(text.split()) <= 40 for text in said.values()), said
