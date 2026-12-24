"""Long-lived resources shared by every request: database, Redis, Claude, the turn runner and memory.

Built once in the app lifespan (main.py) and kept on app.state. Tests inject their own.
Creating them doesn't connect anywhere; the first query or command does.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

import httpx
from fastapi import Depends, HTTPException, Request, status
from redis.asyncio import Redis
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.core.config import Settings
from thea_agent.llm.claude_client import ClaudeClient, LLMUnavailable, ModelT, StreamEvent, make_anthropic
from thea_agent.memory.consolidation import Consolidator
from thea_agent.memory.extraction import Extractor, StructuredLLM
from thea_agent.memory.narrative import NarrativeRefresher
from thea_agent.memory.retrieval import Retriever
from thea_agent.memory.session_end import SessionCloser
from thea_agent.memory.writer import Embedder, MemoryWriter, make_voyage
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.runtime.loop import LLM, TurnRunner
from thea_agent.scheduler.jobs.daily_synthesis import DailySynthesis
from thea_agent.tools.catalog import build_registry
from thea_agent.tools.executor import ToolExecutor
from thea_db.control_store import ControlStore
from thea_db.db import make_engine, make_session_factory
from thea_db.session_store import SessionStore


@dataclass
class AppServices:
    engine: Engine
    session_factory: sessionmaker[Session]
    redis: Redis
    store: SessionStore
    runner: TurnRunner
    closer: SessionCloser
    nightly: DailySynthesis
    control: ControlStore
    http: httpx.AsyncClient  # shared by tools that call outside services


HTTP_TIMEOUT_S = 10.0


class _NoKeyLLM:
    """Stands in when ANTHROPIC_API_KEY is unset, so turns fail plainly instead of the app refusing to start."""

    async def stream_reply(
        self, request: ClaudeRequest, *, model: str, max_tokens: int, temperature: float | None
    ) -> AsyncIterator[StreamEvent]:
        raise LLMUnavailable("ANTHROPIC_API_KEY is not set")
        yield  # pragma: no cover  # makes this an async generator

    async def structured(
        self, request: ClaudeRequest, *, model: str, max_tokens: int, output_format: type[ModelT]
    ) -> ModelT:
        raise LLMUnavailable("ANTHROPIC_API_KEY is not set")


def assemble_services(
    *,
    engine: Engine,
    session_factory: sessionmaker[Session],
    redis: Redis,
    llm: LLM,
    extraction_llm: StructuredLLM,
    embedder: Embedder | None,
    http: httpx.AsyncClient | None = None,
) -> AppServices:
    store = SessionStore(redis)
    retriever = Retriever(session_factory, embedder)
    control = ControlStore(redis)
    http = http or httpx.AsyncClient(timeout=HTTP_TIMEOUT_S)
    tools = ToolExecutor(build_registry(http), session_factory, control, clock=lambda: datetime.now(UTC))
    return AppServices(
        engine=engine,
        session_factory=session_factory,
        redis=redis,
        store=store,
        runner=TurnRunner(session_factory=session_factory, store=store, llm=llm, retriever=retriever, tools=tools),
        closer=SessionCloser(
            session_factory=session_factory,
            store=store,
            extractor=Extractor(extraction_llm),
            writer=MemoryWriter(embedder),
            retriever=retriever,
        ),
        nightly=DailySynthesis(
            Consolidator(session_factory, embedder), NarrativeRefresher(session_factory, extraction_llm)
        ),
        control=control,
        http=http,
    )


def build_services(settings: Settings) -> AppServices:
    engine = make_engine(settings.database_url)
    key = settings.anthropic_api_key
    claude: ClaudeClient | _NoKeyLLM = ClaudeClient(make_anthropic(key.get_secret_value())) if key else _NoKeyLLM()
    voyage = settings.voyage_api_key
    # No Voyage key: memory still works on keywords, entities and recency (ADR 0012).
    embedder = make_voyage(voyage.get_secret_value()) if voyage else None
    return assemble_services(
        engine=engine,
        session_factory=make_session_factory(engine),
        redis=Redis.from_url(settings.redis_url, decode_responses=True),
        llm=claude,
        extraction_llm=claude,
        embedder=embedder,
    )


async def close_services(services: AppServices) -> None:
    await services.http.aclose()
    await services.redis.aclose()
    services.engine.dispose()


def get_services(request: Request) -> AppServices:
    services: AppServices | None = getattr(request.app.state, "services", None)
    if services is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "THEA is still starting up")
    return services


Services = Annotated[AppServices, Depends(get_services)]
