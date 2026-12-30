"""The Home page: rooms, devices and scenes, and one tap to change them.

A tap is Zach's own hand, so everyday things just happen. Anything that opens the house needs a second,
explicit yes (`confirmed`), so a brushed thumb can't unlock a door.
"""

from __future__ import annotations

from collections import defaultdict

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import HomeAct, HomeDevice, HomeResponse, HomeRoom, HomeScene
from thea_agent.core.services import Services
from thea_agent.integrations.home_assistant import Device, settings_for
from thea_agent.tools.registry import ToolFailure

router = APIRouter(prefix="/home", tags=["home"])

ELSEWHERE = "Elsewhere"
OFF = {"off", "closed", "locked", "unavailable", "unknown", "standby", "idle", "paused"}


def _device(d: Device) -> HomeDevice:
    brightness = d.attributes.get("brightness")
    return HomeDevice(
        id=d.id,
        name=d.name,
        kind=d.domain,
        state=d.state,
        on=d.state not in OFF,
        reachable=d.state != "unavailable",
        asks=d.asks and bool(d.actions),
        actions=sorted(d.actions),
        sensor=d.attributes.get("device_class") if d.domain in ("sensor", "binary_sensor") else None,
        unit=d.attributes.get("unit_of_measurement"),
        brightness_percent=round(brightness / 2.55) if isinstance(brightness, int | float) else None,
        temperature=d.attributes.get("current_temperature"),
        target_temperature=d.attributes.get("temperature"),
    )


@router.get("")
async def read_home(services: Services) -> HomeResponse:
    home = services.home
    if not home.configured:
        return HomeResponse(configured=False)
    try:
        devices = await home.devices()
    except ToolFailure as err:
        return HomeResponse(configured=True, problem=str(err))
    rooms: defaultdict[str, list[HomeDevice]] = defaultdict(list)
    for d in sorted(devices, key=lambda d: (d.domain, d.name)):
        if d.domain != "scene":
            rooms[d.room or ELSEWHERE].append(_device(d))
    names = sorted(rooms, key=lambda name: (name == ELSEWHERE, name))
    return HomeResponse(
        configured=True,
        you_are_in=await services.whereabouts.room(devices),
        rooms=[HomeRoom(name=name, devices=rooms[name]) for name in names],
        scenes=[
            HomeScene(id=d.id, name=d.name, asks=d.asks)
            for d in sorted(devices, key=lambda d: d.name)
            if d.domain == "scene"
        ],
    )


@router.post("/act")
async def act(request: HomeAct, services: Services) -> HomeResponse:
    """Does it, and answers with the house as it is now."""
    home = services.home
    try:
        device = next((d for d in await home.devices() if d.id == request.device), None)
        if device is None:
            raise ToolFailure("That device isn't there any more.")
        if device.asks and request.action in device.actions and not request.confirmed:
            raise HTTPException(status.HTTP_409_CONFLICT, "This one needs a second yes.")
        data = settings_for([device.id], request.action, request.model_dump())
        await home.act([device.id], request.action, data, secure=request.confirmed)
    except ToolFailure as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    return await read_home(services)
