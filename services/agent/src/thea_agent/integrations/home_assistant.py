"""Home Assistant: see devices and control them.

Two tools change things. home_control covers what's harmless to get wrong (lights, music, heating) and can be
set to act without asking. home_secure covers anything that opens the house, and always asks. Scripts and
automations aren't offered at all: their names don't say what they do, and one could unlock a door.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from thea_agent.integrations.http import call
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

GROUP = "home_control"
_SWITCHED = {"turn_on", "turn_off", "toggle"}
EVERYDAY: dict[str, set[str]] = {
    "light": _SWITCHED,
    "switch": _SWITCHED,
    "fan": _SWITCHED,
    "media_player": {"turn_on", "turn_off", "media_play", "media_pause"},
    "climate": {"turn_on", "turn_off", "set_temperature"},
}
SECURE: dict[str, set[str]] = {
    "lock": {"lock", "unlock"},
    "cover": {"open_cover", "close_cover", "stop_cover"},  # garage doors and gates are covers too
    "scene": {"turn_on"},  # a scene can include a lock
}
SENSORS = {"temperature", "humidity", "battery", "door", "window", "motion", "occupancy", "garage_door", "smoke"}
_ENTITY = re.compile(r"[a-z_]+\.[a-z0-9_]+")


def _name(state: dict[str, Any]) -> str:
    return str((state.get("attributes") or {}).get("friendly_name") or state["entity_id"])


def _shown(state: dict[str, Any]) -> bool:
    domain = str(state["entity_id"]).partition(".")[0]
    if domain in ("sensor", "binary_sensor"):
        return (state.get("attributes") or {}).get("device_class") in SENSORS
    return domain in EVERYDAY or domain in SECURE


def _line(state: dict[str, Any]) -> str:
    attributes = state.get("attributes") or {}
    unit = attributes.get("unit_of_measurement") or ""
    now, target = attributes.get("current_temperature"), attributes.get("temperature")
    heating = f", now {now}, set to {target}" if now is not None or target is not None else ""
    return f"- {_name(state)} ({state['entity_id']}): {state['state']}{unit}{heating}"


class HomeAssistant:
    def __init__(self, url: str | None, token: str | None, http: httpx.AsyncClient) -> None:
        self._url = (url or "").rstrip("/")
        self._token = token
        self._http = http

    @property
    def configured(self) -> bool:
        return bool(self._url and self._token)

    async def _send(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {self._token}"}
        return await call(self._http, "Home Assistant", method, f"{self._url}/api{path}", headers=headers, **kwargs)

    async def devices(self) -> list[dict[str, Any]]:
        return [s for s in await self._send("GET", "/states") if _shown(s)]

    async def act(self, allowed: dict[str, set[str]], device: str, action: str, data: dict[str, Any]) -> str:
        domain = device.partition(".")[0]
        if not _ENTITY.fullmatch(device) or action not in allowed.get(domain, set()):
            raise ToolFailure("That device can't do that with this tool.")
        found = next((s for s in await self.devices() if s["entity_id"] == device), None)
        if found is None:  # Home Assistant itself says nothing about a device that doesn't exist
            raise ToolFailure("There's no device with that id; list the devices first.")
        await self._send("POST", f"/services/{domain}/{action}", json={"entity_id": device, **data})
        return _name(found)


def home_tools(home: HomeAssistant) -> list[ToolSpec]:
    async def devices(args: dict[str, Any], ctx: ToolContext) -> str:
        words = str(args.get("query") or "").casefold()
        lines = [_line(s) for s in await home.devices() if words in f"{_name(s)} {s['entity_id']}".casefold()]
        return "\n".join(sorted(lines)) or "No matching devices."

    async def control(args: dict[str, Any], ctx: ToolContext) -> str:
        action, data = str(args["action"]), {}
        if "brightness_percent" in args:
            if not str(args["device"]).startswith("light.") or action != "turn_on":
                raise ToolFailure("Brightness only goes with turning on a light.")
            data["brightness_pct"] = args["brightness_percent"]
        if (action == "set_temperature") != ("temperature" in args):
            raise ToolFailure("A temperature goes with set_temperature, and set_temperature needs one.")
        if "temperature" in args:
            data["temperature"] = args["temperature"]
        return f"Done: {await home.act(EVERYDAY, str(args['device']), action, data)}, {action.replace('_', ' ')}."

    async def secure(args: dict[str, Any], ctx: ToolContext) -> str:
        action = str(args["action"])
        return f"Done: {await home.act(SECURE, str(args['device']), action, {})}, {action.replace('_', ' ')}."

    def schema(actions: dict[str, set[str]], **more: Any) -> dict[str, Any]:
        device = {"type": "string", "maxLength": 100, "description": "An id from home_devices, like light.desk"}
        names = sorted(set().union(*actions.values()))
        return {
            "type": "object",
            "properties": {"device": device, "action": {"type": "string", "enum": names}, **more},
            "required": ["device", "action"],
        }

    def summary(args: dict[str, Any]) -> str:
        extra = "".join(
            f", {k.replace('_', ' ')} {args[k]}" for k in ("brightness_percent", "temperature") if k in args
        )
        return f"{str(args['action']).replace('_', ' ').capitalize()}: {args['device']}{extra}"

    return [
        ToolSpec(
            name="home_devices",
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
            description="Control lights, switches, fans, media players and heating.",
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
            description="Locks, garage doors, gates, blinds and scenes. Zach always approves these first.",
            input_schema=schema(SECURE),
            handler=secure,
            writes=True,
            activity="Working the doors",
            summarize=summary,
            is_available=lambda: home.configured,
        ),
    ]
