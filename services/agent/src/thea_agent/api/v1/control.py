"""Emergency stop: halt in-flight turns at their next step and cancel every pending approval."""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter

from thea_agent.api.v1.schemas import StopResponse
from thea_agent.channels.live import LiveStop
from thea_agent.channels.voice import VoiceUnavailable
from thea_agent.core.services import Services

logger = logging.getLogger(__name__)
router = APIRouter(tags=["control"])


@router.post("/stop")
async def stop(services: Services) -> StopResponse:
    now = datetime.now(UTC)
    cancelled = await services.control.stop_everything(now)
    await services.reception.stopped(now)  # if it was a remark of hers, it came at the wrong moment
    services.live.publish(LiveStop())
    try:
        await services.voice.hush()  # the room may still be saying what was already sent
    except VoiceUnavailable as err:  # then nobody is talking there either
        logger.info("couldn't silence the room: %s", err)
    return StopResponse(stopped=True, approvals_cancelled=cancelled)
