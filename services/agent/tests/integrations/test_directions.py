"""Directions through the Google Routes API, mocked."""

import json

import pytest
from connector_fakes import CTX, FakeService

from thea_agent.integrations.directions import Trip, directions_tool, drive
from thea_agent.tools.registry import ToolFailure

ROUTE = {"routes": [{"duration": "1500s", "staticDuration": "1200s", "distanceMeters": 16093, "description": "I-90 E"}]}
PATH = "POST /directions/v2:computeRoutes"


async def test_driving_uses_traffic_and_his_usual_place() -> None:
    fake = FakeService({PATH: ROUTE})
    text = await directions_tool("k", fake.http).handler({"destination": "Logan Airport"}, CTX)
    body = json.loads(fake.seen[0].content)
    assert body["origin"] == {"address": "Boston"} and body["routingPreference"] == "TRAFFIC_AWARE"
    assert (
        fake.seen[0].headers["X-Goog-Api-Key"] == "k" and "routes.duration" in fake.seen[0].headers["X-Goog-FieldMask"]
    )
    assert "25 min" in text and "10.0 mi" in text and "16.1 km" in text and "5 min of that is traffic" in text


async def test_leaving_later_is_local_time_and_walking_has_no_traffic() -> None:
    fake = FakeService({PATH: ROUTE})
    args = {"origin": "A", "destination": "B", "leave_at": "2026-12-25T09:00"}
    await directions_tool("k", fake.http).handler(args, CTX)
    assert json.loads(fake.seen[0].content)["departureTime"] == "2026-12-25T14:00:00Z"
    text = await directions_tool("k", fake.http).handler({**args, "mode": "walk"}, CTX)
    body = json.loads(fake.seen[1].content)
    assert body["travelMode"] == "WALK" and not {"routingPreference", "departureTime"} & body.keys()
    assert "traffic" not in text


async def test_no_route_and_past_times_are_said_plainly() -> None:
    tool = directions_tool("k", FakeService({PATH: {}}).http)
    with pytest.raises(ToolFailure, match="route"):
        await tool.handler({"destination": "Moon"}, CTX)
    with pytest.raises(ToolFailure, match="past"):
        await tool.handler({"destination": "B", "leave_at": "2026-12-01T09:00"}, CTX)
    assert not directions_tool(None, FakeService({}).http).is_available()


async def test_a_trip_is_how_long_it_takes_and_how_much_of_that_is_traffic() -> None:
    fake = FakeService({PATH: ROUTE})
    assert await drive("k", fake.http, "1 Elm St", "5 Oak St") == Trip(seconds=1500, traffic_seconds=300)
