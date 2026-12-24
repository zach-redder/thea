"""Connected accounts: their status, and signing in.

The provider redirects the browser to the web app (WEB_BASE_URL/settings/<provider>), which posts the code
here with the bearer token. That keeps every agent route behind auth, callbacks included.
"""

import asyncio

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import (
    AccountRequest,
    ConnectStarted,
    DisconnectResponse,
    FinishSignInRequest,
    IntegrationList,
    IntegrationOut,
)
from thea_agent.core.services import AppServices, Services
from thea_agent.integrations.google_calendar import CalendarSync
from thea_agent.integrations.oauth import CALENDAR, SignInError
from thea_agent.integrations.plaid import PLAID
from thea_db.db import transaction
from thea_db.repositories import integration_repo

router = APIRouter(prefix="/integrations", tags=["integrations"])


async def _rows(services: AppServices) -> list[integration_repo.IntegrationRow]:
    def read() -> list[integration_repo.IntegrationRow]:
        with transaction(services.session_factory) as session:
            return integration_repo.list_integrations(session)

    return await asyncio.to_thread(read)


@router.get("")
async def list_integrations(services: Services) -> IntegrationList:
    return IntegrationList(
        items=[
            IntegrationOut(
                name=row.name,
                enabled=row.enabled,
                status="connected" if row.name in services.connected_by_key else row.status,
                can_connect=row.enabled
                and (services.bank.configured if row.name == PLAID else services.accounts.configured(row.name)),
            )
            for row in await _rows(services)
        ]
    )


@router.post("/connect")
async def connect(body: AccountRequest, services: Services) -> ConnectStarted:
    if not any(row.name == body.name and row.enabled for row in await _rows(services)):
        raise HTTPException(status.HTTP_409_CONFLICT, "That account is switched off in THEA's database.")
    try:
        started = services.bank.start() if body.name == PLAID else services.accounts.start(body.name)
        return ConnectStarted(authorize_url=await started)
    except SignInError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err


@router.post("/finish")
async def finish(body: FinishSignInRequest, services: Services) -> IntegrationOut:
    try:
        if body.provider == PLAID:
            await services.bank.finish(body.state)
            name = PLAID
        elif body.code is None:
            raise SignInError("There's no sign-in to finish. Start again from Settings.")
        else:
            name = await services.accounts.finish(body.provider, body.state, body.code)
    except SignInError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err)) from err
    return IntegrationOut(name=name, enabled=True, status="connected", can_connect=True)


@router.post("/disconnect")
async def disconnect(body: AccountRequest, services: Services) -> DisconnectResponse:
    try:
        gone = services.bank.disconnect() if body.name == PLAID else services.accounts.disconnect(body.name)
        revocation = await gone
    except SignInError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err
    if body.name == CALENDAR:
        await services.awareness.clear(CalendarSync.source)  # she stops knowing his schedule now, not at the next sync
    return DisconnectResponse(disconnected=True, revocation=revocation)
