"""Which room Zach is in: where they last spoke to her, else the one room with movement in it.

Nobody at home means no room at all, so "lights off" from the office can't darken the wrong house.
"""

from __future__ import annotations

from collections.abc import Iterable

from thea_agent.integrations.home_assistant import Device
from thea_agent.runtime.phone import FRESH
from thea_agent.stats.habits import utc_now
from thea_db.phone_store import PhoneStore
from thea_db.presence_store import PresenceStore

OCCUPIED = {"motion", "occupancy", "presence"}


class Whereabouts:
    def __init__(self, presence: PresenceStore, phone: PhoneStore) -> None:
        self._presence = presence
        self._phone = phone

    async def room(self, devices: Iterable[Device]) -> str | None:
        heard = await self._presence.read()
        place = (await self._phone.read()).get("place")
        if place and utc_now() - place.at <= FRESH["place"] and str(place.value).strip().casefold() != "home":
            if heard is None or heard.seen_at < place.at:  # speaking in a room since then beats the phone
                return None
        if heard is not None:
            return heard.room
        moving = {
            d.room for d in devices if d.room and d.state == "on" and d.attributes.get("device_class") in OCCUPIED
        }
        return moving.pop() if len(moving) == 1 else None
