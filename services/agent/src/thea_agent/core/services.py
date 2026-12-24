"""Long-lived resources shared by every request: database, Redis, the Claude client and the turn runner.

Built once in the app lifespan (main.py) and kept on app.state. Tests inject their own.
Creating them doesn't connect anywhere; the first query or command does.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from redis.asyncio import Redis
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.core.config import Settings
from thea_agent.llm.claude_client import ClaudeClient, LLMUnavailable, StreamEvent, make_anthropic
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.runtime.loop import LLM, TurnRunner
from thea_db.db import make_engine, make_session_factory
from thea_db.session_store import SessionStore


@dataclass
class AppServices:
    engine: Engine
    session_factory: sessionmaker[Session]
    redis: Redis
    store: SessionStore
    runner: TurnRunner


class _NoKeyLLM:
    """Stands in when ANTHROPIC_API_KEY is unset, so turns fail plainly instead of the app refusing to start."""

    async def stream_reply(
        self, request: ClaudeRequest, *, model: str, max_tokens: int, temperature: float | None
    ) -> AsyncIterator[StreamEvent]:
        raise LLMUnavailable("ANTHROPIC_API_KEY is not set")
        yield  # pragma: no cover  # makes this an async generator


def build_services(settings: Settings) -> AppServices:
    engine = make_engine(settings.database_url)
    factory = make_session_factory(engine)
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    store = SessionStore(redis)
    key = settings.anthropic_api_key
    llm: LLM = ClaudeClient(make_anthropic(key.get_secret_value())) if key else _NoKeyLLM()
    return AppServices(
        engine=engine,
        session_factory=factory,
        redis=redis,
        store=store,
        runner=TurnRunner(session_factory=factory, store=store, llm=llm),
    )


async def close_services(services: AppServices) -> None:
    await services.redis.aclose()
    services.engine.dispose()


def get_services(request: Request) -> AppServices:
    services: AppServices | None = getattr(request.app.state, "services", None)
    if services is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "THEA is still starting up")
    return services


Services = Annotated[AppServices, Depends(get_services)]
