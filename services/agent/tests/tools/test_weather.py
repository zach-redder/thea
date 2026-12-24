"""get_weather against a mocked Open-Meteo (no network)."""

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from thea_agent.tools.native.weather import FORECAST_URL, GEOCODE_URL, Weather
from thea_agent.tools.registry import ToolContext, ToolFailure

CTX = ToolContext(session_id=1, now=datetime(2026, 12, 24, tzinfo=UTC), timezone="UTC", location="Boston")

PLACES = {
    "Boston": [
        {
            "name": "Boston",
            "admin1": "Massachusetts",
            "country": "United States",
            "latitude": 42.36,
            "longitude": -71.06,
        }
    ],
    "Paris": [
        {
            "name": "Paris",
            "admin1": "Texas",
            "country": "United States",
            "country_code": "US",
            "latitude": 33.66,
            "longitude": -95.56,
        },
        {
            "name": "Paris",
            "admin1": "Île-de-France",
            "country": "France",
            "country_code": "FR",
            "latitude": 48.85,
            "longitude": 2.35,
        },
    ],
}
FORECAST = {
    "current": {"temperature_2m": -2.4, "weather_code": 71, "wind_speed_10m": 14.2},
    "daily": {
        "time": ["2026-12-24", "2026-12-25"],
        "weather_code": [71, 3],
        "temperature_2m_max": [0.4, 3.0],
        "temperature_2m_min": [-5.0, -1.2],
        "precipitation_probability_max": [80, 10],
    },
}


def client(requests: list[httpx.Request], *, fail: bool = False) -> httpx.AsyncClient:
    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if fail:
            return httpx.Response(503)
        if str(request.url).startswith(GEOCODE_URL):
            return httpx.Response(200, json={"results": PLACES.get(request.url.params["name"], [])})
        assert str(request.url).startswith(FORECAST_URL)
        return httpx.Response(200, json=FORECAST)

    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


async def test_defaults_to_where_he_is_and_gives_both_units() -> None:
    seen: list[httpx.Request] = []
    text = await Weather(client(seen))({}, CTX)
    assert text.splitlines()[0] == "Weather for Boston, Massachusetts, United States."
    assert "Now: light snow, -2°C (28°F), wind 14 km/h." in text
    assert "Thursday 24 Dec: light snow, high 0°C (33°F), low -5°C (23°F), 80% chance of rain or snow." in text
    forecast = seen[-1].url.params
    assert (forecast["latitude"], forecast["longitude"], forecast["forecast_days"]) == ("42.36", "-71.06", "2")


async def test_a_country_hint_picks_the_right_place() -> None:
    seen: list[httpx.Request] = []
    text = await Weather(client(seen))({"place": "Paris, France", "days": 1}, CTX)
    assert "France" in text.splitlines()[0]
    assert seen[-1].url.params["latitude"] == "48.85"


@pytest.mark.parametrize(
    ("args", "ctx", "fail", "message"),
    [
        ({"place": "Nowhereville"}, CTX, False, "couldn't find a place"),
        ({}, ToolContext(1, CTX.now, None, None), False, "don't know where"),
        ({}, CTX, True, "didn't answer"),
    ],
)
async def test_failures_are_sentences(args: dict[str, Any], ctx: ToolContext, fail: bool, message: str) -> None:
    with pytest.raises(ToolFailure, match=message):
        await Weather(client([], fail=fail))(args, ctx)


async def test_days_are_clamped() -> None:
    seen: list[httpx.Request] = []
    await Weather(client(seen))({"days": 40}, CTX)
    assert seen[-1].url.params["forecast_days"] == "7"
