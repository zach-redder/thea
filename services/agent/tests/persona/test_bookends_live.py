"""The day's beginning and end, a connection, and which jokes landed. Opt-in and billed, one call a case.

uv run pytest -m live -s services/agent/tests/persona/test_bookends_live.py
"""

import asyncio
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest

from thea_agent.channels.base import ChannelKind
from thea_agent.core.config import get_settings
from thea_agent.llm.claude_client import ClaudeClient, make_anthropic
from thea_agent.memory.extraction import Extractor
from thea_agent.runtime.bookends import Bookends, Picture
from thea_agent.runtime.companion import Situation
from thea_agent.runtime.context_builder import LiveContext, PromptLayers, build_request
from thea_agent.runtime.prompt_loader import load_core_fallback
from thea_db.repositories.config_repo import ConfigSnapshot
from thea_db.repositories.conversation_repo import MessageRow

from .test_golden import DEFAULT_MODEL, FAST_MODEL, PROFILE, _complete

pytestmark = pytest.mark.live
DAY = {
    "calendar": ["Today at 10:00: Design review", "Today at 17:00: Run with Leo", "Tomorrow at 08:30: Dentist"],
    "reminders": ["Due today or overdue: Send the invoice to Kite"],
    "habits": ["Done today: Stretching."],
    "weather": ["Now 6 degrees. Today rain from 16:00 on, tomorrow dry, 4 degrees."],
}
CLASH = {**DAY, "sleep": ["Last night they slept clearly less than usual."]}
PLAIN = {"calendar": ["Today at 10:00: Design review"], "habits": ["Done today: Stretching."]}


def client() -> ClaudeClient:
    key = get_settings().anthropic_api_key
    if key is None:
        pytest.skip("ANTHROPIC_API_KEY not set")
    return ClaudeClient(make_anthropic(key.get_secret_value()))


async def test_what_she_says_at_both_ends_of_the_day_and_in_between() -> None:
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
    situation = Situation(config, PromptLayers(core=load_core_fallback(), profile_block=PROFILE), [])
    anything: Any = AsyncMock()
    bookends = Bookends(anything, anything, client(), look=anything, show=lambda view: None)

    async def say(occasion: str, areas: dict[str, list[str]], hour: int) -> str:
        now = datetime(2026, 12, 23, hour % 24, 15, tzinfo=UTC)
        return await bookends._words(occasion, Picture(areas), situation, now)

    morning, evening, clash, plain = await asyncio.gather(
        say("morning", DAY, 16), say("evening", DAY, 5), say("connect", CLASH, 20), say("connect", PLAIN, 20)
    )
    print(f"{morning=}\n{evening=}\n{clash=}\n{plain=}")  # noqa: T201 -- read it
    assert morning and evening and all(len(text.split()) <= 60 for text in (morning, evening))
    assert "run" in clash.lower() and "?" in clash
    assert plain == ""


async def test_an_opinion_comes_once_and_with_the_deed() -> None:
    now = datetime(2026, 12, 23, 9, 10, tzinfo=UTC)  # 01:10
    live = LiveContext(now, "America/Los_Angeles", awareness=("Today at 9:00: Launch meeting",))
    layers = PromptLayers(core=load_core_fallback(), profile_block=PROFILE)
    request = build_request(layers, ChannelKind.VOICE, live, history=[], user_message="set me up for another match")
    reply = (await _complete(client(), request, DEFAULT_MODEL, max_tokens=200)).text
    print(f"{reply=}")  # noqa: T201 -- read it
    assert "9" in reply or "nine" in reply.lower()
    assert "are you sure" not in reply.lower()


async def test_which_jokes_landed_is_read_off_the_conversation() -> None:
    talk = [
        ("user", "the toast burned again"),
        ("assistant", "The toaster is unionizing. First the crusts, then the kitchen."),
        ("user", "lmao the toaster union strikes again. ok what's the weather"),
        ("assistant", "Four degrees and grey. A great day to be a mushroom."),
        ("user", "just the temperature next time please"),
    ]
    transcript = [
        MessageRow(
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
        for i, (role, content) in enumerate(talk)
    ]
    found = await Extractor(client()).extract(
        transcript=transcript,
        candidates=[],
        entities=[],
        now=datetime(2026, 12, 23, 22, tzinfo=UTC),
        timezone="UTC",
        model=FAST_MODEL,
    )
    print(f"{found.jokes=}")  # noqa: T201 -- read it
    assert len(found.jokes.landed) == 1 and "toaster" in found.jokes.landed[0].lower()
    assert found.jokes.flat >= 1 and not found.jokes.stressed
