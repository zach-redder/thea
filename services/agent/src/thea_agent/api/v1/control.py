"""Emergency stop: halt in-flight turns at their next step and cancel every pending approval."""

from datetime import UTC, datetime

from fastapi import APIRouter

from thea_agent.api.v1.schemas import StopResponse
from thea_agent.core.services import Services

router = APIRouter(tags=["control"])


@router.post("/stop")
async def stop(services: Services) -> StopResponse:
    cancelled = await services.control.stop_everything(datetime.now(UTC))
    return StopResponse(stopped=True, approvals_cancelled=cancelled)
