"""Agent test helpers. Shared DB/Redis fixtures live in the repo-root conftest.py."""

from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest

from thea_agent.llm.claude_client import Done, LLMUnavailable, StreamEvent, TextDelta, Usage
from thea_agent.runtime.context_builder import ClaudeRequest


class FakeLLM:
    def __init__(self, replies: list[str] | None = None, fail: bool = False) -> None:
        self.replies = list(replies or ["Hey."])
        self.fail = fail
        self.calls: list[tuple[ClaudeRequest, dict[str, Any]]] = []

    async def stream_reply(self, request: ClaudeRequest, **kwargs: Any) -> AsyncIterator[StreamEvent]:
        self.calls.append((request, kwargs))
        if self.fail:
            raise LLMUnavailable("APIConnectionError")
        text = self.replies.pop(0) if self.replies else "Okay."
        for word in text.split(" "):
            yield TextDelta(word + " ")
        yield Done(
            text=text,
            model=kwargs["model"],
            stop_reason="end_turn",
            usage=Usage(input_tokens=10, output_tokens=3, cache_read_tokens=1500, cache_write_tokens=0),
            latency_ms=420,
        )


@pytest.fixture
def fake_llm() -> Callable[..., FakeLLM]:
    return FakeLLM
