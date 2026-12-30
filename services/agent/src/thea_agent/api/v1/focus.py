"""Focus sessions for the dashboard. Design: docs/focus.md."""

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import (
    FocusAllowRequest,
    FocusResponse,
    FocusSession,
    FocusStartRequest,
    KeptOutItem,
    TaskItem,
)
from thea_agent.core.services import AppServices, Services
from thea_agent.focus.session import Locked
from thea_agent.focus.tasks import UnknownTask
from thea_agent.stats.habits import utc_now

router = APIRouter(prefix="/focus", tags=["focus"])


async def _now(services: AppServices) -> FocusResponse:
    state = await services.focus.state()
    session = None
    if state is not None:
        session = FocusSession(
            tasks=[TaskItem.model_validate(t, from_attributes=True) for t in state.tasks],
            started_at=state.started_at,
            until=state.until,
            kept_out=[KeptOutItem(title=k.title, why=k.why, at=k.at) for k in state.kept_out],
            hardcore=state.hardcore,
            locked=state.locked,
            free_for=state.free_for,
        )
    return FocusResponse(session=session, browser=services.focus.browser.connected)


@router.get("")
async def focus(services: Services) -> FocusResponse:
    return await _now(services)


@router.post("/start")
async def start(request: FocusStartRequest, services: Services) -> FocusResponse:
    try:
        await services.focus.start(request.task_ids, utc_now(), minutes=request.minutes, hardcore=request.hardcore)
    except UnknownTask as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from err
    except Locked as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err
    return await _now(services)


@router.post("/end")
async def end(services: Services) -> FocusResponse:
    try:
        await services.focus.end()
    except Locked as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err
    return await _now(services)


@router.post("/allow")
async def allow(request: FocusAllowRequest, services: Services) -> FocusResponse:
    """What was kept out last belongs after all."""
    try:
        await services.focus.fine_last(whole_site=request.whole_site)
    except Locked as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err
    return await _now(services)
