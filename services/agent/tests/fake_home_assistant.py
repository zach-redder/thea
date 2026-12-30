"""A pretend Home Assistant: enough of its REST API to build and try the house without owning one.

Tests use it in-process; `just fake-home` runs it on :8123. Every device is invented.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

TOKEN = "fake-home"

AREAS = {
    "Office": ["light.desk", "light.office_ceiling", "climate.office", "binary_sensor.office_motion"],
    "Bedroom": ["light.bedside", "light.bedroom_ceiling", "fan.bedroom", "binary_sensor.bedroom_motion"],
    "Living Room": ["light.floor", "media_player.tv", "switch.coffee"],
    "Hallway": ["lock.front", "cover.garage"],
}


def _states() -> dict[str, dict[str, Any]]:
    def device(name: str, state: str, **attributes: Any) -> dict[str, Any]:
        return {"state": state, "attributes": {"friendly_name": name, **attributes}}

    return {
        "light.desk": device("Desk lamp", "on", brightness=255),
        "light.office_ceiling": device("Office ceiling", "on", brightness=128),
        "climate.office": device("Thermostat", "heat", current_temperature=69, temperature=70),
        "binary_sensor.office_motion": device("Office motion", "off", device_class="motion"),
        "light.bedside": device("Bedside lamp", "off"),
        "light.bedroom_ceiling": device("Bedroom ceiling", "off"),
        "fan.bedroom": device("Bedroom fan", "off"),
        "binary_sensor.bedroom_motion": device("Bedroom motion", "off", device_class="motion"),
        "light.floor": device("Floor lamp", "off"),
        "media_player.tv": device("TV", "off"),
        "switch.coffee": device("Coffee maker", "off"),
        "lock.front": device("Front door", "locked"),
        "cover.garage": device("Garage door", "closed", device_class="garage"),
        "scene.movie_mode": device("Movie mode", "unknown", entity_id=["light.floor", "media_player.tv"]),
        "scene.leaving": device("Leaving", "unknown", entity_id=["light.desk", "lock.front"]),
        "scene.mystery": device("Mystery", "unknown"),
        "update.core": device("Core update", "off"),
    }


NEXT = {
    "turn_on": "on",
    "turn_off": "off",
    "lock": "locked",
    "unlock": "unlocked",
    "open_cover": "open",
    "close_cover": "closed",
    "media_play": "playing",
    "media_pause": "paused",
}


def make_house() -> FastAPI:
    app = FastAPI()
    app.state.states = _states()
    app.state.calls = []
    app.state.down = False

    @app.middleware("http")
    async def guard(request: Request, call_next: Any) -> Any:
        if app.state.down:
            return PlainTextResponse("", 503)
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return PlainTextResponse("", 401)
        return await call_next(request)

    @app.get("/api/states")
    async def states() -> list[dict[str, Any]]:
        return [{"entity_id": k, **v} for k, v in app.state.states.items()]

    @app.post("/api/template")
    async def template(request: Request) -> PlainTextResponse:
        assert "area_entities" in (await request.json())["template"]
        return PlainTextResponse(json.dumps([{"name": n, "entities": e} for n, e in AREAS.items()]))

    @app.post("/api/services/{domain}/{service}")
    async def service(domain: str, service: str, request: Request) -> list[Any]:
        body = await request.json()
        ids = body["entity_id"] if isinstance(body["entity_id"], list) else [body["entity_id"]]
        app.state.calls.append((f"{domain}.{service}", ids, {k: v for k, v in body.items() if k != "entity_id"}))
        for one in ids:
            if one not in app.state.states or one.partition(".")[0] != domain:
                raise HTTPException(400)
            change(one, service, body)
        return []

    def change(one: str, service: str, body: dict[str, Any]) -> None:
        now = app.state.states[one]
        if one.startswith("scene."):
            for member in now["attributes"].get("entity_id", []):
                change(member, "lock" if member.startswith("lock.") else "turn_on", {})
        elif service == "toggle":
            now["state"] = "off" if now["state"] == "on" else "on"
        elif service in NEXT:
            now["state"] = NEXT[service]
        if "brightness_pct" in body:
            now["attributes"]["brightness"] = round(body["brightness_pct"] * 2.55)
        if "temperature" in body:
            now["attributes"]["temperature"] = body["temperature"]

    return app


app = make_house()
