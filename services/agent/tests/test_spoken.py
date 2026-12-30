"""How soon she starts talking: speech must not wait for anything but the words it needs."""

import asyncio
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, cast

import pytest

from thea_agent.api.v1 import spoken
from thea_agent.api.v1.schemas import StreamDelta, StreamDone, StreamEvent, StreamTool
from thea_agent.api.v1.spoken import speak_along
from thea_agent.channels.voice import VoiceClient


class Mouth:
    def __init__(self) -> None:
        self.said: list[str] = []

    async def synthesize(
        self, text: str, voice: str, previous_text: str | None, *delivery: str | None, reaction: bool = False
    ) -> AsyncIterator[bytes]:
        self.said.append(text)
        yield b"\x01\x02"


DONE = StreamDone(session_id=1, reply="x", created_at=datetime(2026, 1, 1, tzinfo=UTC))


async def heard_before_the_end(*script: StreamEvent | float) -> tuple[list[str], list[StreamEvent]]:
    """Plays a turn; returns what had been said by the time its last event was due, and every event."""
    mouth = Mouth()
    by_the_end: list[str] = []

    async def turn() -> AsyncIterator[StreamEvent]:
        for step in script:
            if isinstance(step, float):
                await asyncio.sleep(step)
            else:
                yield step
        by_the_end.extend(mouth.said)
        yield DONE

    events = [e async for e in speak_along(turn(), cast(VoiceClient, mouth), "v")]
    return by_the_end, events


async def test_a_finished_sentence_is_said_while_a_tool_call_is_still_being_written() -> None:
    said, _ = await heard_before_the_end(StreamDelta(text="Let me check your calendar."), 0.4)
    assert said == ["Let me check your calendar."]


async def test_a_number_cut_in_half_is_not_a_finished_sentence() -> None:
    said, _ = await heard_before_the_end(
        StreamDelta(text="The rent went up by 3."), 0.4, StreamDelta(text="5 percent.")
    )
    assert "The rent went up by 3." not in said


async def test_a_silent_lookup_that_takes_a_moment_is_announced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spoken, "MEANWHILE_S", 0.05)
    tool = StreamTool(session_id=1, call_id="c", name="t", status="running", label="Checking your calendar")
    said, _ = await heard_before_the_end(tool, 0.2)
    assert said == ["Let me check your calendar."]


async def test_a_quick_lookup_is_not_worth_a_word() -> None:
    tool = StreamTool(session_id=1, call_id="c", name="t", status="running", label="Checking your calendar")
    said, _ = await heard_before_the_end(tool, 0.1, StreamDelta(text="You're free all day. "))
    assert said == ["You're free all day."]


async def test_a_lookup_she_already_mentioned_is_not_announced_twice() -> None:
    tool = StreamTool(session_id=1, call_id="c", name="t", status="running", label="Checking your calendar")
    said, _ = await heard_before_the_end(StreamDelta(text="Let me check on that."), tool, 0.1, tool, 0.1)
    assert said == ["Let me check on that."]


async def test_stage_timings_are_logged_without_the_words(caplog: Any) -> None:
    with caplog.at_level(logging.INFO, logger="thea_agent.api.v1.spoken"):
        await heard_before_the_end(StreamDelta(text="A private sentence. "), 0.05)
    [line] = [r.getMessage() for r in caplog.records if "first_audio_ms" in r.getMessage()]
    assert "first_text_ms" in line and "first_sentence_ms" in line
    assert "private" not in line


async def test_a_turn_that_fails_still_raises() -> None:
    async def turn() -> AsyncIterator[StreamEvent]:
        yield StreamDelta(text="Hello there.")
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        [e async for e in speak_along(turn(), cast(VoiceClient, Mouth()), "v")]
