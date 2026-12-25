"""The only module in the repo that calls Claude (ADR 0003).

Takes a ClaudeRequest from runtime.context_builder (system blocks already carry the cache
breakpoint) and streams the reply. Model, temperature and max_tokens come from thea.config via
the caller, never from code. Retries and timeouts are the SDK's (max_retries, timeout); a
failure that survives them surfaces as LLMUnavailable so the loop can answer plainly.

SDK note: anthropic < 1.0 sends anthropic-version 2023-06-01, which still accepts
`temperature` (thea.config.temperature). Version 2026-10-21 rejects sampling parameters, so
moving the SDK to a release that sends it means dropping temperature first.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, TypeVar

import anthropic
import httpx
from pydantic import BaseModel

from thea_agent.runtime.context_builder import ClaudeRequest

DEFAULT_TIMEOUT_S = 60.0
DEFAULT_MAX_RETRIES = 2
# The SDK drops idle connections after 5 s; a new one adds ~200 ms to the first reply after any pause.
KEEP_OPEN = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=300)


class LLMUnavailable(RuntimeError):
    """Claude couldn't be reached or errored after the SDK's own retries."""


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ToolUse:
    id: str
    name: str
    input: dict[str, Any]


@dataclass(frozen=True)
class Done:
    text: str
    model: str
    stop_reason: str | None
    usage: Usage
    latency_ms: int
    tool_calls: list[ToolUse] = field(default_factory=list)
    # The assistant turn as content blocks, to send back with tool results on the next round.
    content: list[dict[str, Any]] = field(default_factory=list)


StreamEvent = TextDelta | Done


def make_anthropic(api_key: str) -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(
        api_key=api_key,
        timeout=DEFAULT_TIMEOUT_S,
        max_retries=DEFAULT_MAX_RETRIES,
        http_client=anthropic.DefaultAsyncHttpxClient(limits=KEEP_OPEN, timeout=DEFAULT_TIMEOUT_S),
    )


def _usage(raw: Any) -> Usage:
    return Usage(
        input_tokens=raw.input_tokens or 0,
        output_tokens=raw.output_tokens or 0,
        cache_read_tokens=getattr(raw, "cache_read_input_tokens", None) or 0,
        cache_write_tokens=getattr(raw, "cache_creation_input_tokens", None) or 0,
    )


ModelT = TypeVar("ModelT", bound=BaseModel)


class ClaudeClient:
    def __init__(self, client: Any) -> None:
        # Typed loosely so tests can pass a fake; in production it's anthropic.AsyncAnthropic.
        self._client = client

    async def stream_reply(
        self, request: ClaudeRequest, *, model: str, max_tokens: int, temperature: float | None
    ) -> AsyncIterator[StreamEvent]:
        params: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": request.system,
            "messages": request.messages,
        }
        if temperature is not None:
            params["temperature"] = temperature
        if request.tools:
            params["tools"] = request.tools
        started = time.monotonic()
        try:
            async with self._client.messages.stream(**params) as stream:
                async for text in stream.text_stream:
                    if text:
                        yield TextDelta(text)
                final = await stream.get_final_message()
        except anthropic.APIError as err:
            raise LLMUnavailable(type(err).__name__) from err
        content: list[dict[str, Any]] = []
        calls: list[ToolUse] = []
        for block in final.content:
            if block.type == "text":
                content.append({"type": "text", "text": block.text})
            elif block.type == "tool_use":
                calls.append(ToolUse(id=block.id, name=block.name, input=dict(block.input or {})))
                content.append(
                    {"type": "tool_use", "id": block.id, "name": block.name, "input": dict(block.input or {})}
                )
        yield Done(
            text="".join(block.text for block in final.content if block.type == "text"),
            model=final.model,
            stop_reason=final.stop_reason,
            usage=_usage(final.usage),
            latency_ms=int((time.monotonic() - started) * 1000),
            tool_calls=calls,
            content=content,
        )

    async def structured(
        self, request: ClaudeRequest, *, model: str, max_tokens: int, output_format: type[ModelT]
    ) -> ModelT:
        """One non-streaming call whose reply must validate against `output_format` (structured output)."""
        try:
            message = await self._client.messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=request.system,
                messages=request.messages,
                output_format=output_format,
            )
        except anthropic.APIError as err:
            raise LLMUnavailable(type(err).__name__) from err
        except ValueError as err:  # the SDK's parse/validation failures
            raise LLMUnavailable("invalid structured output") from err
        output = message.parsed_output
        if message.stop_reason == "refusal" or not isinstance(output, output_format):
            raise LLMUnavailable(f"no structured output (stop_reason={message.stop_reason})")
        return output
