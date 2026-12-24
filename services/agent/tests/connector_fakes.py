"""A mocked outside service: records requests, answers from a table keyed by "METHOD path"."""

from datetime import UTC, datetime
from typing import Any

import httpx

from thea_agent.tools.registry import ToolContext, ToolSpec

CTX = ToolContext(
    session_id=1, now=datetime(2026, 12, 24, 17, tzinfo=UTC), timezone="America/New_York", location="Boston"
)


class FakeService:
    def __init__(self, answers: dict[str, Any], status: int = 200) -> None:
        self.answers = answers
        self.status = status
        self.seen: list[httpx.Request] = []
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "secret detail"})
        answer = self.answers.get(f"{request.method} {request.url.path}")
        if answer is None:
            return httpx.Response(404)
        return httpx.Response(200, text=answer) if isinstance(answer, str) else httpx.Response(200, json=answer)


def by_name(tools: list[ToolSpec]) -> dict[str, ToolSpec]:
    return {t.name: t for t in tools}


class Tokens:
    """Every account signed in."""

    async def access_token(self, integration: str) -> str:
        return f"{integration}-token"

    def client_id(self, integration: str) -> str:
        return f"{integration}-app"
