"""Travel time and distance from the Google Routes API, with live traffic when driving."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from thea_agent.integrations.http import call
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELDS = "routes.duration,routes.staticDuration,routes.distanceMeters,routes.description"
MODES = {"drive": "DRIVE", "transit": "TRANSIT", "walk": "WALK", "bike": "BICYCLE"}

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "destination": {"type": "string", "minLength": 1, "maxLength": 300},
        "origin": {"type": "string", "maxLength": 300, "description": "Leave out to start from Zach's usual place"},
        "mode": {"type": "string", "enum": list(MODES), "description": "Default drive"},
        "leave_at": {
            "type": "string",
            "pattern": r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$",
            "description": "Zach's local time, e.g. 2026-05-04T08:30. Leave out for now. Only for drive and transit.",
        },
    },
    "required": ["destination"],
}


def _length(seconds: float) -> str:
    minutes = round(seconds / 60)
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest} min" if hours else f"{minutes} min"


def _seconds(raw: object) -> float:
    return float(str(raw or "0s").removesuffix("s"))


@dataclass(frozen=True)
class Trip:
    seconds: float
    traffic_seconds: float  # how much of that is because of traffic


async def _route(key: str | None, http: httpx.AsyncClient, body: dict[str, Any]) -> dict[str, Any]:
    headers = {"X-Goog-Api-Key": key or "", "X-Goog-FieldMask": FIELDS}
    data = await call(http, "Google Maps", "POST", ROUTES_URL, json=body, headers=headers)
    if not data.get("routes"):
        raise ToolFailure("Google Maps found no route between those places.")
    route: dict[str, Any] = data["routes"][0]
    return route


async def drive(key: str | None, http: httpx.AsyncClient, origin: str, destination: str) -> Trip:
    """Driving there now, with the traffic there is."""
    body = {
        "origin": {"address": origin},
        "destination": {"address": destination},
        "travelMode": MODES["drive"],
        "routingPreference": "TRAFFIC_AWARE",
    }
    route = await _route(key, http, body)
    took = _seconds(route.get("duration"))
    return Trip(took, max(took - _seconds(route.get("staticDuration")), 0))


def directions_tool(key: str | None, http: httpx.AsyncClient) -> ToolSpec:
    async def directions(args: dict[str, Any], ctx: ToolContext) -> str:
        origin = args.get("origin") or ctx.location
        if not origin:
            raise ToolFailure("She needs to know where the trip starts.")
        mode = str(args.get("mode") or "drive")
        body: dict[str, Any] = {
            "origin": {"address": origin},
            "destination": {"address": args["destination"]},
            "travelMode": MODES[mode],
        }
        if mode == "drive":
            body["routingPreference"] = "TRAFFIC_AWARE"
        if args.get("leave_at") and mode in ("drive", "transit"):
            try:
                local = datetime.fromisoformat(args["leave_at"])
            except ValueError as err:
                raise ToolFailure("That isn't a real date and time.") from err
            leave = local.replace(tzinfo=ZoneInfo(ctx.timezone) if ctx.timezone else UTC).astimezone(UTC)
            if leave < ctx.now - timedelta(minutes=5):
                raise ToolFailure("That departure time is in the past.")
            if leave > ctx.now:  # Google refuses a departure even a moment ago; "now" is its default
                body["departureTime"] = f"{leave:%Y-%m-%dT%H:%M:%SZ}"
        route = await _route(key, http, body)
        took, usual = _seconds(route.get("duration")), _seconds(route.get("staticDuration"))
        meters = float(route.get("distanceMeters") or 0)
        text = f"{origin} to {args['destination']} ({mode}): {_length(took)}, "
        text += f"{meters / 1609.344:.1f} mi ({meters / 1000:.1f} km)"
        if route.get("description"):
            text += f" via {route['description']}"
        if mode == "drive" and took - usual >= 60:
            text += f". {_length(took - usual)} of that is traffic"
        return text + "."

    return ToolSpec(
        name="get_directions",
        outside=False,
        group="get_directions",
        description="Travel time and distance between two places, with current or predicted traffic when driving.",
        input_schema=SCHEMA,
        handler=directions,
        activity="Checking the route",
        is_available=lambda: bool(key),
    )
