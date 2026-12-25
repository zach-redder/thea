"""Zach's own names and rooms for devices (environment.devices/rooms), keyed by device_address."""

from __future__ import annotations

from typing import cast

from sqlalchemy import Table, select
from sqlalchemy.orm import Session

from thea_db.models.environment import Devices, Rooms

_devices = cast(Table, Devices.__table__)
_rooms = cast(Table, Rooms.__table__)


def device_names(session: Session) -> dict[str, tuple[str, str | None]]:
    """address -> (name, room)"""
    query = (
        select(_devices.c.device_address, _devices.c.name, _rooms.c.name)
        .join(_rooms, _rooms.c.id == _devices.c.room_id, isouter=True)
        .where(_devices.c.device_address.is_not(None))
    )
    return {str(address): (str(name), room) for address, name, room in session.execute(query)}
