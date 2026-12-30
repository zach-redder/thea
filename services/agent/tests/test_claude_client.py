"""ClaudeClient maps our request onto the SDK and its streamed result back. The SDK is faked: no API calls."""

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest
from pydantic import BaseModel

from thea_agent.llm.claude_client import (
    THINKING_ROOM,
    ClaudeClient,
    Done,
    LLMUnavailable,
    TextDelta,
    ToolUse,
    make_anthropic,
)
from thea_agent.runtime.context_builder import ClaudeRequest

REQUEST = ClaudeRequest(
    system=[
        {"type": "text", "text": "persona", "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "now"},
    ],
    messages=[{"role": "user", "content": "hi"}],
)


def client_for(fake: Any) -> ClaudeClient:
    return ClaudeClient(SimpleNamespace(beta=SimpleNamespace(messages=fake)))


def started(kind: str) -> Any:
    return SimpleNamespace(type="content_block_start", content_block=SimpleNamespace(type=kind))


def text_piece(text: str) -> Any:
    delta = SimpleNamespace(type="text_delta", text=text)
    return SimpleNamespace(type="content_block_delta", delta=delta)


def note_piece(text: str) -> Any:
    delta = SimpleNamespace(type="thinking_delta", thinking=text)
    return SimpleNamespace(type="content_block_delta", delta=delta)


class FakeStream:
    def __init__(self, events: list[Any], final: Any) -> None:
        self._events = [text_piece(e) if isinstance(e, str) else e for e in events]
        self._final = final

    async def __aenter__(self) -> "FakeStream":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def __aiter__(self) -> AsyncIterator[Any]:
        for event in self._events:
            yield event

    async def get_final_message(self) -> Any:
        return self._final


class FakeMessages:
    def __init__(self, stream: FakeStream | Exception) -> None:
        self._stream = stream
        self.calls: list[dict[str, Any]] = []

    def stream(self, **kwargs: Any) -> FakeStream:
        self.calls.append(kwargs)
        if isinstance(self._stream, Exception):
            raise self._stream
        return self._stream


def final_message(stop_reason: str = "end_turn", text: str = "Hey there.") -> Any:
    return SimpleNamespace(
        model="model-big",
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(
            input_tokens=12, output_tokens=4, cache_read_input_tokens=1400, cache_creation_input_tokens=None
        ),
    )


async def collect(client: ClaudeClient, **kwargs: Any) -> list[Any]:
    return [event async for event in client.stream_reply(REQUEST, **kwargs)]


async def test_streams_deltas_then_done_with_usage() -> None:
    fake = FakeMessages(FakeStream(["Hey", " there."], final_message()))
    client = client_for(fake)

    events = await collect(client, model="model-big", max_tokens=512)

    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Hey", " there."]
    done = events[-1]
    assert isinstance(done, Done)
    assert done.text == "Hey there."
    assert done.model == "model-big"
    assert (done.usage.input_tokens, done.usage.output_tokens) == (12, 4)
    assert (done.usage.cache_read_tokens, done.usage.cache_write_tokens) == (1400, 0)
    assert done.latency_ms >= 0


async def test_request_passes_system_blocks_untouched_and_sends_no_sampling_settings() -> None:
    fake = FakeMessages(FakeStream(["ok"], final_message(text="ok")))
    await collect(client_for(fake), model="model-small", max_tokens=256)

    call = fake.calls[0]
    assert call["system"] is REQUEST.system  # the cache breakpoint travels as built
    assert call["messages"] == REQUEST.messages
    assert call["model"] == "model-small" and call["max_tokens"] == 256 + THINKING_ROOM
    assert not {"temperature", "top_p", "top_k"} & set(call)


async def test_a_refusal_is_reported_not_spoken_as_text() -> None:
    fake = FakeMessages(FakeStream([], final_message(stop_reason="refusal", text="")))
    done = (await collect(client_for(fake), model="m", max_tokens=64))[-1]
    assert isinstance(done, Done) and done.stop_reason == "refusal"


async def test_api_failures_become_llm_unavailable() -> None:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    fake = FakeMessages(anthropic.APIConnectionError(request=request))
    with pytest.raises(LLMUnavailable):
        await collect(client_for(fake), model="m", max_tokens=64)


class Answer(BaseModel):
    summary: str


class FakeParse:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []

    async def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def parsed(output: Any, stop_reason: str = "end_turn") -> Any:
    return SimpleNamespace(parsed_output=output, stop_reason=stop_reason, model="model-small")


async def test_structured_output_returns_the_validated_model() -> None:
    fake = FakeParse(parsed(Answer(summary="Talked about the launch.")))
    result = await client_for(fake).structured(REQUEST, model="model-small", max_tokens=500, output_format=Answer)
    assert result == Answer(summary="Talked about the launch.")
    call = fake.calls[0]
    assert (call["model"], call["output_format"], call["system"]) == ("model-small", Answer, REQUEST.system)
    assert "temperature" not in call


@pytest.mark.parametrize(
    "response",
    [
        parsed(None),
        parsed(Answer(summary="x"), stop_reason="refusal"),
        parsed(Answer(summary="x"), stop_reason="schema_enforcement_failed"),
        parsed(Answer(summary="x"), stop_reason="max_tokens"),
    ],
)
async def test_missing_or_refused_structured_output_is_unavailable(response: Any) -> None:
    with pytest.raises(LLMUnavailable):
        await client_for(FakeParse(response)).structured(REQUEST, model="m", max_tokens=10, output_format=Answer)


async def test_structured_output_api_errors_are_unavailable() -> None:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    fake = FakeParse(anthropic.APIConnectionError(request=request))
    with pytest.raises(LLMUnavailable):
        await client_for(fake).structured(REQUEST, model="m", max_tokens=10, output_format=Answer)


async def test_tools_are_sent_and_tool_calls_come_back_with_the_raw_content() -> None:
    final = SimpleNamespace(
        model="model-big",
        stop_reason="tool_use",
        content=[
            SimpleNamespace(type="text", text="Let me check."),
            SimpleNamespace(type="tool_use", id="tu_1", name="get_weather", input={"place": "Boston"}),
        ],
        usage=SimpleNamespace(
            input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0
        ),
    )
    fake = FakeMessages(FakeStream(["Let me check."], final))
    tools = [{"name": "get_weather", "description": "d", "input_schema": {"type": "object"}}]
    request = ClaudeRequest(system=REQUEST.system, messages=REQUEST.messages, tools=tools)
    events = [e async for e in client_for(fake).stream_reply(request, model="m", max_tokens=64)]

    assert fake.calls[0]["tools"] is tools
    done = events[-1]
    assert isinstance(done, Done) and done.stop_reason == "tool_use"
    assert done.tool_calls == [ToolUse(id="tu_1", name="get_weather", input={"place": "Boston"})]
    assert done.content == [
        {"type": "text", "text": "Let me check."},
        {"type": "tool_use", "id": "tu_1", "name": "get_weather", "input": {"place": "Boston"}},
    ]


async def test_no_tools_means_no_tools_parameter() -> None:
    fake = FakeMessages(FakeStream(["ok"], final_message(text="ok")))
    await collect(client_for(fake), model="m", max_tokens=64)
    assert "tools" not in fake.calls[0]


def test_the_connection_survives_a_pause_in_the_conversation() -> None:
    pool = make_anthropic("k")._client._transport._pool  # type: ignore[attr-defined]
    assert pool._keepalive_expiry >= 120


class Block(SimpleNamespace):
    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


USED = SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0)


async def test_thinking_goes_back_exactly_as_it_came_and_a_note_is_said() -> None:
    hidden = Block(type="thinking", thinking="", signature="s1")
    note = Block(type="thinking", thinking="Found it, opening it now.", signature="s2")
    switched = Block(type="fallback", to={"model": "other"})
    call = SimpleNamespace(type="tool_use", id="tu_1", name="open", input={})
    final = SimpleNamespace(model="m", stop_reason="tool_use", content=[hidden, note, switched, call], usage=USED)
    events = [
        started("thinking"),
        note_piece(""),
        started("thinking"),
        note_piece("Found it, "),
        note_piece("opening it now."),
    ]
    out = await collect(client_for(FakeMessages(FakeStream(events, final))), model="claude-sonnet-5-6", max_tokens=64)

    assert "".join(e.text for e in out if isinstance(e, TextDelta)) == "Found it, opening it now."
    done = out[-1]
    assert done.text == "Found it, opening it now."
    assert done.content == [
        {"type": "thinking", "thinking": "", "signature": "s1"},
        {"type": "thinking", "thinking": "Found it, opening it now.", "signature": "s2"},
        {"type": "fallback", "to": {"model": "other"}},
        {"type": "tool_use", "id": "tu_1", "name": "open", "input": {}},
    ]


async def test_what_is_streamed_is_what_is_kept_when_there_are_several_pieces() -> None:
    final = SimpleNamespace(
        model="m",
        stop_reason="end_turn",
        content=[
            Block(type="thinking", thinking="Looked it up.", signature="s"),
            SimpleNamespace(type="text", text="It's 4."),
        ],
        usage=USED,
    )
    events = [started("thinking"), note_piece("Looked it up."), started("text"), "It's 4."]
    out = await collect(client_for(FakeMessages(FakeStream(events, final))), model="claude-sonnet-5-6", max_tokens=64)
    assert "".join(e.text for e in out if isinstance(e, TextDelta)) == "Looked it up.\n\nIt's 4." == out[-1].text


async def test_the_notice_about_an_interrupted_answer_is_not_said() -> None:
    notice = "This part of the response was interrupted before it finished."
    final = SimpleNamespace(
        model="m",
        stop_reason="max_tokens",
        content=[Block(type="thinking", thinking=notice, signature="s")],
        usage=USED,
    )
    events = [started("thinking"), note_piece(notice[:20]), note_piece(notice[20:])]
    out = await collect(client_for(FakeMessages(FakeStream(events, final))), model="claude-sonnet-5-6", max_tokens=64)
    assert [e for e in out if isinstance(e, TextDelta)] == [] and out[-1].text == ""


async def test_how_hard_to_think_is_always_said() -> None:
    fake = FakeMessages(FakeStream(["ok"], final_message(text="ok")))
    await collect(client_for(fake), model="claude-sonnet-5-6", max_tokens=64)
    await collect(client_for(fake), model="claude-sonnet-5-6", max_tokens=64, effort="medium")
    assert [c["output_config"] for c in fake.calls] == [{"effort": "low"}, {"effort": "medium"}]


async def test_only_sonnet_gets_notes_and_another_model_to_turn_to() -> None:
    fake = FakeMessages(FakeStream(["ok"], final_message(text="ok")))
    await collect(client_for(fake), model="claude-sonnet-5-6", max_tokens=64)
    await collect(client_for(fake), model="claude-haiku-5-5", max_tokens=64)
    sonnet, haiku = fake.calls
    assert sonnet["thinking"] == {"type": "adaptive", "display": "updates"} and sonnet["fallbacks"] == "default"
    assert set(sonnet["betas"]) == {"thinking-display-updates-2026-08-18", "server-side-fallback-2026-07-01"}
    assert not {"thinking", "fallbacks", "betas"} & set(haiku)


async def test_the_work_so_far_is_cached_between_steps_but_a_first_question_is_not() -> None:
    fake = FakeMessages(FakeStream(["ok"], final_message(text="ok")))
    results = [{"type": "tool_result", "tool_use_id": "t", "content": "x"}]
    working = ClaudeRequest(system=REQUEST.system, messages=[{"role": "user", "content": results}])
    async for _ in client_for(fake).stream_reply(working, model="m", max_tokens=64):
        pass
    await collect(client_for(fake), model="m", max_tokens=64)
    assert fake.calls[0]["cache_control"] == {"type": "ephemeral"} and "cache_control" not in fake.calls[1]
