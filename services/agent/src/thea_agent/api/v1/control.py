"""Emergency stop: halt in-flight turns at their next step and cancel every pending approval."""

from datetime import UTC, datetime

from fastapi import APIRouter

from thea_agent.api.v1.schemas import StopResponse
from thea_agent.core.services import Services

router = APIRouter(tags=["control"])


@router.post("/stop")
async def stop(services: Services) -> StopResponse:
    control = services.control
    await control.request_stop(datetime.now(UTC))
    cancelled = 0
    for approval in await control.pending_approvals():
        cancelled += await control.decide(approval.id, "stopped")
    return StopResponse(stopped=True, approvals_cancelled=cancelled)
