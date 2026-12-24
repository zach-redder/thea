import asyncio
import time
from importlib.metadata import version
from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import text

from thea_agent.api.v1.schemas import DependencyStatus, DetailedHealthResponse, HealthResponse
from thea_agent.core.services import AppServices

router = APIRouter(tags=["health"])
SERVICE = "thea-agent"
PROBE_TIMEOUT_S = 2.0
# Callers within this window share one result, so an unauthenticated burst costs one probe.
PROBE_CACHE_S = 5.0


@router.get("/health")
async def health() -> HealthResponse:
    """Liveness: unauthenticated, so Docker/compose and uptime checks can call it."""
    return HealthResponse(service=SERVICE, version=version(SERVICE))


def _postgres_ok(services: AppServices) -> None:
    # wait_for can't cancel a thread, so the bound has to hold inside it too.
    with services.engine.connect() as conn:
        conn.execute(text(f"SET LOCAL statement_timeout = {int(PROBE_TIMEOUT_S * 1000)}"))
        conn.execute(text("SELECT 1"))


async def _probe(name: str, check: Any) -> DependencyStatus:
    try:
        await asyncio.wait_for(check, timeout=PROBE_TIMEOUT_S)
    except Exception as err:  # noqa: BLE001 -- a readiness probe reports any failure, it doesn't raise
        # Only the error type: connection strings and hosts stay out of an unauthenticated endpoint.
        return DependencyStatus(name=name, ok=False, detail=type(err).__name__)
    return DependencyStatus(name=name, ok=True)


class Prober:
    """Single-flight, briefly cached dependency checks: at most one probe in flight per app."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._result: list[DependencyStatus] | None = None
        self._at = 0.0

    def _fresh(self) -> bool:
        return self._result is not None and time.monotonic() - self._at < PROBE_CACHE_S

    async def check(self, services: AppServices) -> list[DependencyStatus]:
        if self._fresh() and self._result is not None:
            return self._result
        async with self._lock:
            if not (self._fresh() and self._result is not None):
                self._result = list(
                    await asyncio.gather(
                        _probe("postgres", asyncio.to_thread(_postgres_ok, services)),
                        _probe("redis", services.store.ping()),
                    )
                )
                self._at = time.monotonic()
            return self._result


@router.get("/health/detailed")
async def health_detailed(request: Request) -> DetailedHealthResponse:
    """Readiness of Postgres and Redis. Voice and home probes arrive with those services."""
    services: AppServices | None = getattr(request.app.state, "services", None)
    if services is None:
        deps = [DependencyStatus(name=n, ok=False, detail="not started") for n in ("postgres", "redis")]
    else:
        prober: Prober | None = getattr(request.app.state, "health_prober", None)
        if prober is None:
            prober = request.app.state.health_prober = Prober()
        deps = await prober.check(services)
    return DetailedHealthResponse(service=SERVICE, version=version(SERVICE), dependencies=deps)
