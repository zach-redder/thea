"""Home Assistant: see devices and control them.

Two tools change things. home_control covers what's harmless to get wrong (lights, music, heating) and can be
set to act without asking. home_secure covers anything that opens the house, and always asks. Scripts and
automations aren't offered at all: their names don't say what they do, and one could unlock a door.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from thea_agent.integrations.http import call
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

logger = logging.getLogger(__name__)

GROUP = "home_control"
_SWITCHED = {"turn_on", "turn_off", "toggle"}
EVERYDAY: dict[str, set[str]] = {
    "light": _SWITCHED,
    "switch": _SWITCHED,
    "fan": _SWITCHED,
    "media_player": {"turn_on", "turn_off", "media_play", "media_pause"},
    "climate": {"turn_on", "turn_off", "set_temperature"},
    "scene": {"turn_on"},  # only when everything in it is everyday, see Device.asks
}
SECURE: dict[str, set[str]] = {
    "lock": {"lock", "unlock"},
    "cover": {"open_cover", "close_cover", "stop_cover"},  # garage doors and gates are covers too
    "scene": {"turn_on"},
}
SENSORS = {"temperature", "humidity", "battery", "door", "window", "motion", "occupancy", "garage_door", "smoke"}
_ENTITY = re.compile(r"[a-z_]+\.[a-z0-9_]+")


AREAS_FOR_S = 300.0  # rooms rarely change; states are always fresh
_AREAS = (
    "{% set ns = namespace(rooms=[]) %}{% for a in areas() %}"
    "{% set ns.rooms = ns.rooms + [{'name': area_name(a), 'entities': area_entities(a)}] %}{% endfor %}"
    "{{ ns.rooms | tojson }}"
)


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    room: str | None
    state: str
    attributes: dict[str, Any]

    @property
    def domain(self) -> str:
        return self.id.partition(".")[0]

    @property
    def asks(self) -> bool:
        """Whether changing it needs a yes. A scene does unless every device in it is an everyday one."""
        if self.domain != "scene":
            return self.domain not in EVERYDAY
        members = self.attributes.get("entity_id")
        if not isinstance(members, list) or not members:
            return True
        return any(str(m).partition(".")[0] not in EVERYDAY for m in members)

    @property
    def actions(self) -> set[str]:
        return EVERYDAY.get(self.domain) or SECURE.get(self.domain) or set()


Known = Callable[[], Awaitable[dict[str, tuple[str, str | None]]]]


async def _nothing_known() -> dict[str, tuple[str, str | None]]:
    return {}


def _shown(entity: str, attributes: dict[str, Any]) -> bool:
    domain = entity.partition(".")[0]
    if domain in ("sensor", "binary_sensor"):
        return attributes.get("device_class") in SENSORS
    return domain in EVERYDAY or domain in SECURE


def _line(device: Device) -> str:
    attributes = device.attributes
    unit = attributes.get("unit_of_measurement") or ""
    now, target = attributes.get("current_temperature"), attributes.get("temperature")
    heating = f", now {now}, set to {target}" if now is not None or target is not None else ""
    room = f" in {device.room}" if device.room else ""
    asks = ", needs home_secure" if device.domain == "scene" and device.asks else ""
    return f"- {device.name} ({device.id}){room}: {device.state}{unit}{heating}{asks}"


class HomeAssistant:
    """`known` gives Zach's own names and rooms per entity id; they win over Home Assistant's."""

    def __init__(self, url: str | None, token: str | None, http: httpx.AsyncClient, known: Known | None = None) -> None:
        self._url = (url or "").rstrip("/")
        self._token = token
        self._http = http
        self._known = known or _nothing_known
        self._areas: dict[str, str] = {}
        self._areas_until = 0.0

    @property
    def configured(self) -> bool:
        return bool(self._url and self._token)

    async def _send(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {self._token}"}
        return await call(self._http, "Home Assistant", method, f"{self._url}/api{path}", headers=headers, **kwargs)

    async def _rooms(self) -> dict[str, str]:
        if time.monotonic() >= self._areas_until:
            try:
                areas = await self._send("POST", "/template", json={"template": _AREAS})
                self._areas = {str(e): str(a["name"]) for a in areas for e in a["entities"]}
            except (ToolFailure, KeyError, TypeError) as err:  # rooms are a help; devices work without them
                logger.warning("couldn't read the rooms (%s)", type(err).__name__)
            self._areas_until = time.monotonic() + AREAS_FOR_S
        return self._areas

    async def devices(self) -> list[Device]:
        states, rooms, known = await asyncio.gather(self._send("GET", "/states"), self._rooms(), self._known())
        found = []
        for state in states:
            entity, attributes = str(state["entity_id"]), state.get("attributes") or {}
            if not _shown(entity, attributes):
                continue
            name, room = known.get(entity, (None, None))
            found.append(
                Device(
                    id=entity,
                    name=name or str(attributes.get("friendly_name") or entity),
                    room=room or rooms.get(entity),
                    state=str(state["state"]),
                    attributes=attributes,
                )
            )
        return found

    async def act(self, ids: Sequence[str], action: str, data: dict[str, Any], *, secure: bool) -> list[Device]:
        """`secure`: this call may change things that need a yes, and somebody gave it."""
        if not all(_ENTITY.fullmatch(i) for i in ids):
            raise ToolFailure("That isn't a device id; list the devices first.")
        there = {d.id: d for d in await self.devices()}
        if any(i not in there for i in ids):  # Home Assistant itself says nothing about a device that doesn't exist
            raise ToolFailure("There's no device with that id; list the devices first.")
        chosen = [there[i] for i in dict.fromkeys(ids)]
        if any(action not in d.actions for d in chosen):
            raise ToolFailure("That device can't do that.")
        if not secure and any(d.asks for d in chosen):
            raise ToolFailure("That opens or locks something, so it needs home_secure.")
        for domain in dict.fromkeys(d.domain for d in chosen):
            same = [d.id for d in chosen if d.domain == domain]
            await self._send("POST", f"/services/{domain}/{action}", json={"entity_id": same, **data})
        return chosen


def settings_for(ids: Sequence[str], action: str, args: Mapping[str, Any]) -> dict[str, Any]:
    """Brightness and temperature in Home Assistant's terms, refused where they make no sense."""
    data: dict[str, Any] = {}
    if args.get("brightness_percent") is not None:
        if action != "turn_on" or not all(i.startswith("light.") for i in ids):
            raise ToolFailure("Brightness only goes with turning on a light.")
        data["brightness_pct"] = args["brightness_percent"]
    if (action == "set_temperature") != (args.get("temperature") is not None):
        raise ToolFailure("A temperature goes with set_temperature, and set_temperature needs one.")
    if args.get("temperature") is not None:
        data["temperature"] = args["temperature"]
    return data


def home_tools(home: HomeAssistant) -> list[ToolSpec]:
    async def devices(args: dict[str, Any], ctx: ToolContext) -> str:
        words = str(args.get("query") or "").casefold()
        lines = [_line(d) for d in await home.devices() if words in f"{d.name} {d.id} {d.room or ''}".casefold()]
        return "\n".join(sorted(lines)) or "No matching devices."

    async def control(args: dict[str, Any], ctx: ToolContext) -> str:
        return await _do(args, secure=False)

    async def secure(args: dict[str, Any], ctx: ToolContext) -> str:
        return await _do(args, secure=True)

    async def _do(args: dict[str, Any], *, secure: bool) -> str:
        action = str(args["action"])
        acted = await home.act(args["devices"], action, settings_for(args["devices"], action, args), secure=secure)
        return f"Done: {', '.join(d.name for d in acted)}, {action.replace('_', ' ')}."

    def schema(actions: dict[str, set[str]], **more: Any) -> dict[str, Any]:
        devices = {
            "type": "array",
            "items": {"type": "string", "maxLength": 100},
            "minItems": 1,
            "maxItems": 50,
            "description": "Ids from home_devices, like light.desk",
        }
        names = sorted(set().union(*actions.values()))
        return {
            "type": "object",
            "properties": {"devices": devices, "action": {"type": "string", "enum": names}, **more},
            "required": ["devices", "action"],
        }

    def summary(args: dict[str, Any]) -> str:
        extra = "".join(
            f", {k.replace('_', ' ')} {args[k]}" for k in ("brightness_percent", "temperature") if k in args
        )
        return f"{str(args['action']).replace('_', ' ').capitalize()}: {', '.join(args['devices'])}{extra}"

    return [
        ToolSpec(
            name="home_devices",
            outside=False,
            group=GROUP,
            description="Zach's smart-home devices and sensors: their ids and current state.",
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string", "maxLength": 100, "description": "Only names with this"}},
            },
            handler=devices,
            activity="Looking around the house",
            is_available=lambda: home.configured,
        ),
        ToolSpec(
            name="home_control",
            group=GROUP,
            description="Control lights, switches, fans, media players, heating and harmless scenes.",
            input_schema=schema(
                EVERYDAY,
                brightness_percent={"type": "integer", "minimum": 1, "maximum": 100},
                temperature={"type": "number", "minimum": 5, "maximum": 95, "description": "In the home's own unit"},
            ),
            handler=control,
            writes=True,
            act_then_tell=True,
            activity="Adjusting the house",
            summarize=summary,
            is_available=lambda: home.configured,
        ),
        ToolSpec(
            name="home_secure",
            group=GROUP,
            description="Locks, garage doors, gates, blinds, and scenes with them. Zach always approves these first.",
            input_schema=schema(SECURE),
            handler=secure,
            writes=True,
            activity="Working the doors",
            summarize=summary,
            is_available=lambda: home.configured,
        ),
    ]
