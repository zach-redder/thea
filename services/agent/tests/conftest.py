"""Agent test helpers. Shared DB/Redis fixtures live in the repo-root conftest.py."""

from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest

from thea_agent.llm.claude_client import Done, LLMUnavailable, StreamEvent, TextDelta, Usage
from thea_agent.memory.writer import EmbeddingUnavailable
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


class FakeEmbedder:
    """Deterministic bag-of-words vectors: shared words -> high cosine similarity. No network."""

    _STOP = frozenset("a an the is are was to of in on at and or for my his her their it this that".split())

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.documents: list[str] = []
        self.queries: list[str] = []

    def _vector(self, text: str) -> list[float]:
        import hashlib
        import math
        import re

        from thea_db.repositories.memory_repo import EMBEDDING_DIM

        v = [0.0] * EMBEDDING_DIM
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            if word not in self._STOP:
                v[int(hashlib.sha256(word.encode()).hexdigest(), 16) % EMBEDDING_DIM] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.fail:
            raise EmbeddingUnavailable("fake outage")
        self.documents.extend(texts)
        return [self._vector(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        if self.fail:
            raise EmbeddingUnavailable("fake outage")
        self.queries.append(text)
        return self._vector(text)


@pytest.fixture
def fake_embedder() -> Callable[..., FakeEmbedder]:
    return FakeEmbedder
