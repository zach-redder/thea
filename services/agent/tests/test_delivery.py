"""How she says it, and the sound she makes before she has an answer."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, cast

import pytest

from thea_agent.api.v1 import spoken
from thea_agent.api.v1.schemas import StreamDelta, StreamDone, StreamEvent, StreamSaying, StreamTone, StreamTool
from thea_agent.api.v1.spoken import speak_along
from thea_agent.channels.voice import VoiceClient, VoiceUnavailable
from thea_agent.llm.claude_client import TextDelta
from thea_agent.runtime.delivery import Tones, untoned
from thea_agent.runtime.meanwhile import meanwhile

DONE = StreamDone(session_id=1, reply="x", created_at=datetime(2026, 1, 1, tzinfo=UTC))


def through(*pieces: str) -> list[Any]:
    tones = Tones()
    out = [e for piece in pieces for e in tones.feed(piece)]
    return [e.text if isinstance(e, TextDelta) else e.name for e in [*out, *tones.rest()]]


def test_a_direction_is_taken_out_of_the_words_even_in_pieces() -> None:
    assert through("[dry] Third time today.") == ["dry", "Third time today."]
    assert through("Done. [d", "ry", "] Again.") == ["Done. ", "dry", "Again."]


@pytest.mark.parametrize("text", ["See [the docs](x).", "a[0] = 1", "[shouts] no", "It ends with ["])
def test_other_brackets_are_just_text(text: str) -> None:
    assert "".join(through(*text)) == text


def test_what_is_kept_has_no_directions() -> None:
    assert untoned("[soft] Go to bed.\n\n[dry] Please.") == "Go to bed.\n\nPlease."


# --- what she says while something takes a moment


@pytest.mark.parametrize(
    ("doing", "said"),
    [
        ("Checking your calendar", "Let me check your calendar."),
        ("Looking at your habits", "Let me look at your habits."),
        ("Searching the web", "Let me search the web."),
        ("Thinking back", "Let me think back."),
        ("Reading an email", "Let me read the email."),
    ],
)
def test_a_lookup_is_named_the_way_a_person_would(doing: str, said: str) -> None:
    assert meanwhile(doing) == said


@pytest.mark.parametrize("doing", ["Setting a reminder", "Putting that on", "Working on it", ""])
def test_what_is_simply_done_needs_no_words_first(doing: str) -> None:
    assert meanwhile(doing) is None


# --- when it's said


class Mouth:
    starts_in = 0.0

    def __init__(self, *, breaks: bool = False) -> None:
        self.said: list[tuple[str, str | None, bool]] = []
        self.breaks = breaks

    async def synthesize(
        self, text: str, voice: str, previous_text: str | None, delivery: str | None = None, reaction: bool = False
    ) -> AsyncIterator[bytes]:
        self.said.append((text, delivery, reaction))
        if reaction and self.breaks:
            raise VoiceUnavailable("no")
        yield b"\x01\x02"


async def play(mouth: Mouth, *script: StreamEvent | float, **more: Any) -> list[StreamEvent]:
    async def turn() -> AsyncIterator[StreamEvent]:
        for step in script:
            if isinstance(step, float):
                await asyncio.sleep(step)
            else:
                yield step
        yield DONE

    return [e async for e in speak_along(turn(), cast(VoiceClient, mouth), "v", **more)]


def tool(status: str = "running", label: str | None = "Checking your calendar") -> StreamTool:
    return StreamTool(session_id=1, call_id="c", name="t", status=status, label=label)  # type: ignore[arg-type]


ANSWER = StreamDelta(text="You have one meeting.")


@pytest.fixture(autouse=True)
def impatient(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spoken, "MEANWHILE_S", 0.1)


async def test_thinking_alone_gets_no_filler() -> None:
    mouth = Mouth()
    await play(mouth, 0.4, ANSWER)
    assert [s[0] for s in mouth.said] == ["You have one meeting."]


async def test_a_lookup_that_takes_a_moment_is_mentioned_once() -> None:
    mouth = Mouth()
    await play(mouth, tool(), 0.3, tool("done"), tool(), 0.3, tool("done"), ANSWER)
    assert mouth.said == [("Let me check your calendar.", None, True), ("You have one meeting.", None, False)]


async def test_a_quick_lookup_is_not() -> None:
    mouth = Mouth()
    await play(mouth, tool(), 0.02, tool("done"), 0.3, ANSWER)
    assert [s[0] for s in mouth.said] == ["You have one meeting."]


async def test_nor_one_she_mentioned_herself() -> None:
    mouth = Mouth()
    await play(mouth, StreamDelta(text="Hang on, that was Tuesday I think."), tool(), 0.3, ANSWER)
    assert [s[0] for s in mouth.said] == ["Hang on, that was Tuesday I think.", "You have one meeting."]


async def test_when_that_fails_the_answer_is_still_said() -> None:
    mouth = Mouth(breaks=True)
    events = await play(mouth, tool(), 0.3, ANSWER)
    assert mouth.said[-1][0] == "You have one meeting."
    assert not [e for e in events if e.type == "speech_failed"]


async def test_a_direction_is_for_one_sentence_and_never_reaches_a_screen() -> None:
    mouth = Mouth()
    events = await play(
        mouth,
        StreamDelta(text="Your meeting moved to ten. "),
        StreamTone(delivery="dry"),
        StreamDelta(text="Third time this week. It's in room four."),
        usual="soft",
    )
    assert [s[:2] for s in mouth.said] == [
        ("Your meeting moved to ten.", "soft"),
        ("Third time this week.", "dry"),
        ("It's in room four.", "soft"),
    ]
    assert not [e for e in events if isinstance(e, StreamTone)]


async def test_screens_hear_which_sentence_is_being_said_before_its_sound() -> None:
    events = await play(Mouth(), StreamDelta(text="First the bank. Then the gym."))
    kinds = [(e.type, getattr(e, "text", "")) for e in events if e.type in ("saying", "audio")]
    assert kinds == [("saying", "First the bank."), ("audio", ""), ("saying", "Then the gym."), ("audio", "")]


async def test_in_a_room_the_screen_waits_until_the_sentence_begins() -> None:
    class Far(Mouth):
        starts_in = 1.5

        async def synthesize(self, *args: Any, **more: Any) -> AsyncIterator[bytes]:
            return
            yield b""

    events = await play(Far(), StreamDelta(text="First the bank."))
    assert [e.in_ms for e in events if isinstance(e, StreamSaying)] == [1500]
