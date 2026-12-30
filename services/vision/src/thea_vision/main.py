"""Vision service: the camera on this computer, for the agent only (ADR 0035). It listens on this machine alone."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version

import httpx
import uvicorn
from fastapi import Depends, FastAPI, HTTPException

from thea_contracts import EyesCommand, EyesStatus, Still
from thea_vision.camera import Webcam
from thea_vision.config import get_settings
from thea_vision.detector import Detector
from thea_vision.publisher import AgentLink
from thea_vision.security import require_token
from thea_vision.watcher import Watcher

SERVICE = "thea-vision"
PORT = 8020
TIMEOUT_S = 5.0


def create_app(watcher: Watcher | None = None) -> FastAPI:
    http: httpx.AsyncClient | None = None
    running = watcher is None  # a test does its own looking
    if watcher is None:
        settings = get_settings()
        http = httpx.AsyncClient(timeout=TIMEOUT_S)
        token = settings.thea_api_token.get_secret_value() if settings.thea_api_token else None
        link = AgentLink(settings.agent_url, token, http)
        watcher = Watcher(Webcam(settings.camera_index), Detector(), link.tell)
    eyes = watcher

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logging.getLogger("thea_vision").setLevel(logging.INFO)
        looking = asyncio.create_task(eyes.run()) if running else None
        yield
        if looking is not None:
            looking.cancel()
            await asyncio.gather(looking, return_exceptions=True)
        if http is not None:
            await http.aclose()

    app = FastAPI(title="THEA Vision", version=version(SERVICE), lifespan=lifespan)
    needs_token = [Depends(require_token)]

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE, "version": version(SERVICE)}

    @app.get("/api/v1/eyes", dependencies=needs_token)
    async def status() -> EyesStatus:
        return eyes.status

    @app.post("/api/v1/eyes", dependencies=needs_token)
    async def command(asked: EyesCommand) -> EyesStatus:
        eyes.want(asked.watch)
        if not asked.watch:
            await eyes.step()  # another program is waiting for the camera
        return eyes.status

    @app.post("/api/v1/look", dependencies=needs_token)
    async def look() -> Still:
        still = eyes.look()
        if still is None:
            raise HTTPException(409, "There isn't one person alone to look at.")
        return still

    return app


app = create_app()


def run() -> None:
    uvicorn.run("thea_vision.main:app", host="127.0.0.1", port=PORT)
