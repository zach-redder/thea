import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from thea_agent.api.v1 import health
from thea_agent.api.v1 import router as v1_router
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.logging import configure_logging
from thea_agent.core.services import AppServices, build_services, close_services
from thea_agent.scheduler.proactive import build_scheduler
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo

logger = logging.getLogger(__name__)


async def _owner_timezone(services: AppServices) -> str | None:
    """thea.config timezone for the nightly job; UTC if the database isn't reachable yet."""

    def read() -> str | None:
        with transaction(services.session_factory) as session:
            config = config_repo.get_config(session)
            return config.timezone if config else None

    try:
        return await asyncio.to_thread(read)
    except Exception as err:  # startup must not depend on Postgres being up first
        logger.warning("couldn't read the timezone at startup (%s); scheduling in UTC", type(err).__name__)
        return None


async def _switched_on(services: AppServices) -> bool:
    def read() -> bool:
        with transaction(services.session_factory) as session:
            config = config_repo.get_config(session)
            return config is None or config.mode != mode_repo.OFF

    return await asyncio.to_thread(read)


def create_app(settings: Settings | None = None, services: AppServices | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if services is not None:  # injected (tests): the caller owns their lifecycle
            app.state.services = services
            yield
            return
        app.state.services = built = build_services(settings)
        scheduler = build_scheduler(
            closer=built.closer,
            nightly=built.nightly,
            timezone=await _owner_timezone(built),
            syncs=built.syncs,
            reminders=built.reminders,
            brief=built.brief,
            recording=built.transcripts,
            on=lambda: _switched_on(built),
        )
        scheduler.start()
        try:
            yield
        finally:
            scheduler.shutdown(wait=False)
            await close_services(built)

    app = FastAPI(title="THEA Agent", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        # The same page on this PC, whichever way its address was typed.
        allow_origins=[
            *settings.cors_origins,
            *(o.replace("//localhost", "//127.0.0.1") for o in settings.cors_origins),
        ],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(health.router)
    app.include_router(v1_router)
    return app


app = create_app()


def run() -> None:
    uvicorn.run("thea_agent.main:app", host="0.0.0.0", port=8000)  # noqa: S104 -- LAN/container service
