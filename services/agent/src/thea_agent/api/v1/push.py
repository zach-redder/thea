"""Turning notifications on and off for a device, and trying them out."""

from fastapi import APIRouter

from thea_agent.api.v1.schemas import PushDone, PushKey, PushSent, PushSubscribeRequest, PushUnsubscribeRequest
from thea_agent.channels.push import TEST_TTL_S, Device, Note
from thea_agent.core.services import Services
from thea_agent.stats.habits import utc_now

router = APIRouter(prefix="/push", tags=["push"])


@router.get("/key")
async def key(services: Services) -> PushKey:
    """What a browser needs to subscribe. Null when no VAPID keys are set."""
    return PushKey(public_key=services.notifier.public_key)


@router.post("/subscribe")
async def subscribe(request: PushSubscribeRequest, services: Services) -> PushDone:
    device = Device(request.endpoint, request.keys.p256dh, request.keys.auth, request.device)
    await services.notifier.subscribe(device, at=utc_now())
    return PushDone(done=True)


@router.post("/unsubscribe")
async def unsubscribe(request: PushUnsubscribeRequest, services: Services) -> PushDone:
    await services.notifier.unsubscribe(request.endpoint)
    return PushDone(done=True)


@router.post("/test")
async def test(services: Services) -> PushSent:
    note = Note("THEA", "This is how I'll reach you.", tag="test")
    return PushSent(sent=await services.notifier.notify(note, ttl_s=TEST_TTL_S))
