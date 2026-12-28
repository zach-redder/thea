"""The camera in his room: its switch, what she wrote down, and lending it to hand control (ADR 0035)."""

from fastapi import APIRouter

from thea_agent.api.v1.schemas import DeleteResponse, EyesState, EyesSwitch, SeenItem
from thea_agent.core.services import Services

router = APIRouter(prefix="/eyes", tags=["eyes"])


async def _state(services: Services) -> EyesState:
    eyes = services.eyes
    return EyesState(
        on=eyes.on,
        watching=eyes.watching,
        problem=eyes.problem,
        present=eyes.present,
        company=eyes.company,
        seen=[SeenItem(at=n.at, text=n.text) for n in await eyes.notes()],
    )


@router.get("")
async def get_eyes(services: Services) -> EyesState:
    return await _state(services)


@router.post("")
async def switch_eyes(request: EyesSwitch, services: Services) -> EyesState:
    await services.eyes.switch(request.on)
    return await _state(services)


@router.post("/hands")
async def lend_eyes(request: EyesSwitch, services: Services) -> EyesState:
    """Hand control needs the webcam (on), or is done with it. Said again every half minute while it's in use."""
    await services.eyes.lend(request.on)
    return await _state(services)


@router.post("/forget")
async def forget_seen(services: Services) -> DeleteResponse:
    await services.eyes.forget()
    return DeleteResponse(deleted=True)
