"""Opt-in live check against the real API: `uv run pytest -m live`. Costs about a cent; run sparingly.

Proves the request shape works end to end and, the one thing fakes can't, that the stable prefix
is actually served from the prompt cache on the second call. Synthetic prompt only.
"""

import os
from datetime import UTC, datetime

import pytest

from thea_agent.channels.base import ChannelKind
from thea_agent.core.config import get_settings
from thea_agent.llm.claude_client import ClaudeClient, Done, make_anthropic
from thea_agent.runtime.context_builder import LiveContext, PromptLayers, build_request
from thea_agent.runtime.persona_guard import find_banned
from thea_agent.runtime.prompt_loader import load_core_fallback

pytestmark = pytest.mark.live

MODEL = os.environ.get("THEA_LIVE_MODEL", "claude-sonnet-4-6")
# Neutral filler so the prefix clears the model's minimum cacheable length (1024 tokens on Sonnet 4.6).
FILLER = [f"Background note {i}: keep replies plain, warm and short; prefer one clear answer." for i in range(40)]


async def test_reply_streams_and_the_prefix_is_cached() -> None:
    key = get_settings().anthropic_api_key
    if key is None:
        pytest.skip("ANTHROPIC_API_KEY not set")
    client = ClaudeClient(make_anthropic(key.get_secret_value()))
    layers = PromptLayers(core=load_core_fallback(), profile_block="## Profile\nname: Sam", situational=FILLER)
    live = LiveContext(now=datetime.now(UTC), timezone="UTC")

    dones: list[Done] = []
    for text in ("Hey, quick one: what's my name?", "Thanks."):
        request = build_request(layers, ChannelKind.WEB, live, history=[], user_message=text)
        events = [e async for e in client.stream_reply(request, model=MODEL, max_tokens=60, temperature=None)]
        done = events[-1]
        assert isinstance(done, Done)
        dones.append(done)

    assert "Sam" in dones[0].text
    assert find_banned(dones[0].text) == []
    assert dones[0].usage.cache_write_tokens + dones[0].usage.cache_read_tokens > 0
    assert dones[1].usage.cache_read_tokens > 0, "second call missed the prompt cache"
