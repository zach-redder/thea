"""Inbound triggers from the perception services (voice, vision). Service-to-service, same bearer token."""

from fastapi import APIRouter, status

from thea_agent.api.v1 import room_turns
from thea_agent.api.v1._not_implemented import not_implemented
from thea_agent.api.v1.voice import chosen_voice
from thea_agent.core.services import Services
from thea_contracts import Trigger, VisionEvent, VoiceUtterance

router = APIRouter(prefix="/triggers", tags=["triggers"])


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def receive_trigger(trigger: Trigger, services: Services) -> None:
    """What the camera noticed goes to her eyes.

    Words heard in a room are answered there, in the background. The phone has its own endpoint."""
    if isinstance(trigger, VisionEvent):
        services.eyes.saw(trigger)
        return
    if not isinstance(trigger, VoiceUtterance):
        not_implemented("trigger handling")
    await room_turns.hear(services, trigger, lambda: chosen_voice(services))
