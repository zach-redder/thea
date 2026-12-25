"""ClaudeClient maps our request onto the SDK and its streamed result back. The SDK is faked: no API calls."""

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest
from pydantic import BaseModel

from thea_agent.llm.claude_client import ClaudeClient, Done, LLMUnavailable, TextDelta, ToolUse, make_anthropic
from thea_agent.runtime.context_builder import ClaudeRequest

REQUEST = ClaudeRequest(
    system=[
        {"type": "text", "text": "persona", "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "now"},
    ],
    messages=[{"role": "user", "content": "hi"}],
)


class FakeStream:
    def __init__(self, chunks: list[str], final: Any) -> None:
        self._chunks, self._final = chunks, final

    async def __aenter__(self) -> "FakeStream":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    @property
    async def text_stream(self) -> AsyncIterator[str]:  # the SDK exposes an async iterator property
        for chunk in self._chunks:
            yield chunk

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
    client = ClaudeClient(SimpleNamespace(messages=fake))

    events = await collect(client, model="model-big", max_tokens=512, temperature=0.6)

    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Hey", " there."]
    done = events[-1]
    assert isinstance(done, Done)
    assert done.text == "Hey there."
    assert done.model == "model-big"
    assert (done.usage.input_tokens, done.usage.output_tokens) == (12, 4)
    assert (done.usage.cache_read_tokens, done.usage.cache_write_tokens) == (1400, 0)
    assert done.latency_ms >= 0


async def test_request_passes_system_blocks_untouched_and_omits_unset_temperature() -> None:
    fake = FakeMessages(FakeStream(["ok"], final_message(text="ok")))
    await collect(ClaudeClient(SimpleNamespace(messages=fake)), model="model-small", max_tokens=256, temperature=None)

    call = fake.calls[0]
    assert call["system"] is REQUEST.system  # the cache breakpoint travels as built
    assert call["messages"] == REQUEST.messages
    assert call["model"] == "model-small" and call["max_tokens"] == 256
    assert "temperature" not in call


async def test_a_refusal_is_reported_not_spoken_as_text() -> None:
    fake = FakeMessages(FakeStream([], final_message(stop_reason="refusal", text="")))
    done = (await collect(ClaudeClient(SimpleNamespace(messages=fake)), model="m", max_tokens=64, temperature=None))[-1]
    assert isinstance(done, Done) and done.stop_reason == "refusal"


async def test_api_failures_become_llm_unavailable() -> None:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    fake = FakeMessages(anthropic.APIConnectionError(request=request))
    with pytest.raises(LLMUnavailable):
        await collect(ClaudeClient(SimpleNamespace(messages=fake)), model="m", max_tokens=64, temperature=None)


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
    result = await ClaudeClient(SimpleNamespace(messages=fake)).structured(
        REQUEST, model="model-small", max_tokens=500, output_format=Answer
    )
    assert result == Answer(summary="Talked about the launch.")
    call = fake.calls[0]
    assert (call["model"], call["output_format"], call["system"]) == ("model-small", Answer, REQUEST.system)
    assert "temperature" not in call


@pytest.mark.parametrize("response", [parsed(None), parsed(Answer(summary="x"), stop_reason="refusal")])
async def test_missing_or_refused_structured_output_is_unavailable(response: Any) -> None:
    with pytest.raises(LLMUnavailable):
        await ClaudeClient(SimpleNamespace(messages=FakeParse(response))).structured(
            REQUEST, model="m", max_tokens=10, output_format=Answer
        )


async def test_structured_output_api_errors_are_unavailable() -> None:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    fake = FakeParse(anthropic.APIConnectionError(request=request))
    with pytest.raises(LLMUnavailable):
        await ClaudeClient(SimpleNamespace(messages=fake)).structured(
            REQUEST, model="m", max_tokens=10, output_format=Answer
        )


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
    events = [
        e
        async for e in ClaudeClient(SimpleNamespace(messages=fake)).stream_reply(
            request, model="m", max_tokens=64, temperature=None
        )
    ]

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
    await collect(ClaudeClient(SimpleNamespace(messages=fake)), model="m", max_tokens=64, temperature=None)
    assert "tools" not in fake.calls[0]


def test_the_connection_survives_a_pause_in_the_conversation() -> None:
    pool = make_anthropic("k")._client._transport._pool  # type: ignore[attr-defined]
    assert pool._keepalive_expiry >= 120
