"""The only module in the repo that calls Claude (ADR 0003).

Takes a ClaudeRequest from runtime.context_builder (system blocks already carry the cache
breakpoint) and streams the reply. The model comes from thea.config via the caller, never from code.
Retries and timeouts are the SDK's (max_retries, timeout); a failure that survives them surfaces as
LLMUnavailable so the loop can answer plainly.

These models always decide for themselves whether to think (ADR 0023). So:
- `effort` says how hard; there is no temperature any more, and sending one is an error,
- `max_tokens` is what the reply may take; the room for thinking is added here,
- thinking blocks go back exactly as they came, and nothing already sent may be changed afterwards.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, TypeVar

import anthropic
import httpx
from pydantic import BaseModel

from thea_agent.runtime.context_builder import ClaudeRequest

DEFAULT_TIMEOUT_S = 60.0
DEFAULT_MAX_RETRIES = 2
# Thinking counts towards max_tokens; without room for it a short reply comes back empty. Only what's used is paid.
THINKING_ROOM = 6000
# Sonnet's remarks between tool calls arrive as thinking blocks, empty unless asked for.
NOTES_BETA = "thinking-display-updates-2026-08-18"
# When a safety check declines something harmless, another model answers within the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
_INTERRUPTED = "This part of the response was interrupted before it finished."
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
Effort = Literal["low", "medium", "high"]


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


def _params(request: ClaudeRequest, model: str, max_tokens: int, effort: Effort) -> dict[str, Any]:
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens + THINKING_ROOM,
        "system": request.system,
        "messages": request.messages,
        "output_config": {"effort": effort},
    }
    if "sonnet" in model:  # Haiku has neither
        params["thinking"] = {"type": "adaptive", "display": "updates"}
        params["fallbacks"] = "default"
        params["betas"] = [NOTES_BETA, FALLBACK_BETA]
    return params


class _Said:
    """What there is to say of a reply as it arrives: its text, and its notes in paragraphs of their own."""

    def __init__(self) -> None:
        self.text = ""
        self._kind = ""
        self._new_block = False
        self._held = ""

    def take(self, event: Any) -> str:
        if event.type == "content_block_start":
            self._new_block, self._held = True, ""
            return ""
        if event.type != "content_block_delta":
            return ""
        if event.delta.type == "text_delta":
            kind, piece = "text", event.delta.text
        elif event.delta.type == "thinking_delta":
            kind, piece = "note", self._held + event.delta.thinking
            if _INTERRUPTED.startswith(piece):  # the API's own notice, not her words
                self._held = piece
                return ""
            self._held = ""
        else:
            return ""
        if not piece:
            return ""
        if self.text and self._new_block and "note" in (kind, self._kind):
            piece = "\n\n" + piece
        self._kind, self._new_block = kind, False
        self.text += piece
        return str(piece)


class ClaudeClient:
    def __init__(self, client: Any) -> None:
        # Typed loosely so tests can pass a fake; in production it's anthropic.AsyncAnthropic.
        self._client = client

    async def stream_reply(
        self, request: ClaudeRequest, *, model: str, max_tokens: int, effort: Effort = "low"
    ) -> AsyncIterator[StreamEvent]:
        params = _params(request, model, max_tokens, effort)
        if request.tools:
            params["tools"] = request.tools
        if request.messages and isinstance(request.messages[-1]["content"], list):
            # In the middle of a job every step sends all the earlier ones again, screenshots included.
            params["cache_control"] = {"type": "ephemeral"}
        started = time.monotonic()
        said = _Said()
        try:
            async with self._client.beta.messages.stream(**params) as stream:
                async for event in stream:
                    if piece := said.take(event):
                        yield TextDelta(piece)
                final = await stream.get_final_message()
        except anthropic.APIError as err:
            raise LLMUnavailable(type(err).__name__) from err
        except ValueError as err:  # a tool's arguments that aren't JSON
            raise LLMUnavailable("unreadable reply") from err
        content: list[dict[str, Any]] = []
        calls: list[ToolUse] = []
        for block in final.content:
            if block.type == "text":
                if block.text.strip():  # an empty one is refused when it's sent back
                    content.append({"type": "text", "text": block.text})
            elif block.type == "tool_use":
                calls.append(ToolUse(id=block.id, name=block.name, input=dict(block.input or {})))
                content.append(
                    {"type": "tool_use", "id": block.id, "name": block.name, "input": dict(block.input or {})}
                )
            else:
                content.append(block.to_dict())
        yield Done(
            text=said.text,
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
            message = await self._client.beta.messages.parse(
                **_params(request, model, max_tokens, "low"), output_format=output_format
            )
        except anthropic.APIError as err:
            raise LLMUnavailable(type(err).__name__) from err
        except ValueError as err:  # the SDK's parse/validation failures
            raise LLMUnavailable("invalid structured output") from err
        output = message.parsed_output
        if message.stop_reason != "end_turn" or not isinstance(output, output_format):
            raise LLMUnavailable(f"no structured output (stop_reason={message.stop_reason})")
        return output
