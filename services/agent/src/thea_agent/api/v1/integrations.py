"""Connected accounts: their status, and signing in to Google.

Google redirects the browser to the web app (WEB_BASE_URL/settings/google), which posts the code here
with the bearer token. That keeps every agent route behind auth, callbacks included.
"""

import asyncio

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import (
    ConnectStarted,
    DisconnectResponse,
    GoogleFinishRequest,
    IntegrationList,
    IntegrationOut,
)
from thea_agent.core.services import Services
from thea_agent.integrations.google_auth import CALENDAR, GoogleAuthError
from thea_agent.integrations.google_calendar import CalendarSync
from thea_db.db import transaction
from thea_db.repositories import integration_repo

router = APIRouter(prefix="/integrations", tags=["integrations"])


@router.get("")
async def list_integrations(services: Services) -> IntegrationList:
    def read() -> list[integration_repo.IntegrationRow]:
        with transaction(services.session_factory) as session:
            return integration_repo.list_integrations(session)

    def state(row: integration_repo.IntegrationRow) -> str:
        # GitHub signs in with a token from .env, so nothing ever writes its row.
        return "connected" if row.name == "github" and services.github.configured else row.status

    return IntegrationList(
        items=[
            IntegrationOut(
                name=row.name,
                enabled=row.enabled,
                status=state(row),
                can_connect=row.name == CALENDAR and row.enabled and services.google.configured,
            )
            for row in await asyncio.to_thread(read)
        ]
    )


@router.post("/google/connect")
async def connect_google(services: Services) -> ConnectStarted:
    try:
        return ConnectStarted(authorize_url=await services.google.start())
    except GoogleAuthError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err


@router.post("/google/finish")
async def finish_google(body: GoogleFinishRequest, services: Services) -> IntegrationOut:
    try:
        await services.google.finish(body.state, body.code)
    except GoogleAuthError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err)) from err
    return IntegrationOut(name=CALENDAR, enabled=True, status="connected", can_connect=True)


@router.post("/google/disconnect")
async def disconnect_google(services: Services) -> DisconnectResponse:
    revoked = await services.google.disconnect(CALENDAR)
    await services.awareness.clear(CalendarSync.source)  # she stops knowing his schedule now, not at the next sync
    return DisconnectResponse(disconnected=True, revoked=revoked)
