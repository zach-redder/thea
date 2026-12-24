import asyncio
from importlib.metadata import version
from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import text

from thea_agent.api.v1.schemas import DependencyStatus, DetailedHealthResponse, HealthResponse
from thea_agent.core.services import AppServices

router = APIRouter(tags=["health"])
SERVICE = "thea-agent"
PROBE_TIMEOUT_S = 2.0


@router.get("/health")
async def health() -> HealthResponse:
    """Liveness: unauthenticated, so Docker/compose and uptime checks can call it."""
    return HealthResponse(service=SERVICE, version=version(SERVICE))


def _postgres_ok(services: AppServices) -> None:
    with services.engine.connect() as conn:
        conn.execute(text("SELECT 1"))


async def _probe(name: str, check: Any) -> DependencyStatus:
    try:
        await asyncio.wait_for(check, timeout=PROBE_TIMEOUT_S)
    except Exception as err:  # noqa: BLE001 -- a readiness probe reports any failure, it doesn't raise
        # Only the error type: connection strings and hosts stay out of an unauthenticated endpoint.
        return DependencyStatus(name=name, ok=False, detail=type(err).__name__)
    return DependencyStatus(name=name, ok=True)


@router.get("/health/detailed")
async def health_detailed(request: Request) -> DetailedHealthResponse:
    """Readiness of Postgres and Redis. Voice and home probes arrive with those services."""
    services: AppServices | None = getattr(request.app.state, "services", None)
    if services is None:
        deps = [DependencyStatus(name=n, ok=False, detail="not started") for n in ("postgres", "redis")]
    else:
        deps = list(
            await asyncio.gather(
                _probe("postgres", asyncio.to_thread(_postgres_ok, services)),
                _probe("redis", services.store.ping()),
            )
        )
    return DetailedHealthResponse(service=SERVICE, version=version(SERVICE), dependencies=deps)
