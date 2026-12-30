"""get_weather: current conditions and a short daily forecast from Open-Meteo (no API key).

Place names are geocoded with Open-Meteo's geocoding API; with no place, the owner's
thea.config.location is used. Temperatures come back in both units, so she can use whichever
he's used to without guessing.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import httpx

from thea_agent.tools.registry import ToolContext, ToolFailure, ToolOutput, ToolSpec
from thea_agent.tools.views import WeatherDay, WeatherView

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
MAX_DAYS = 7
HOURS = 24  # on the curve
TIMEOUT_S = 8.0

# WMO weather interpretation codes (Open-Meteo docs).
_CODES = {
    0: "clear",
    1: "mostly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "freezing fog",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    56: "freezing drizzle",
    57: "heavy freezing drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    66: "freezing rain",
    67: "heavy freezing rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light showers",
    81: "showers",
    82: "violent showers",
    85: "snow showers",
    86: "heavy snow showers",
    95: "thunderstorms",
    96: "thunderstorms with hail",
    99: "thunderstorms with heavy hail",
}

INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "place": {
            "type": "string",
            "description": "City or town, e.g. 'Boston' or 'Paris, France'. Omit for where Zach is.",
        },
        "days": {
            "type": "integer",
            "minimum": 1,
            "maximum": MAX_DAYS,
            "description": "How many days of forecast, starting today (default 2).",
        },
    },
    "additionalProperties": False,
}


def _temp(c: float | None) -> str:
    if c is None:
        return "?"
    return f"{round(c)}°C ({round(c * 9 / 5 + 32)}°F)"


def _describe(code: Any) -> str:
    return _CODES.get(int(code), "unsettled") if isinstance(code, (int, float)) else "unknown"


def _view(label: str, current: dict[str, Any], hourly: dict[str, Any], daily: dict[str, Any]) -> WeatherView | None:
    """For the screen. None when something it needs is missing: the words are enough then."""
    try:
        now = str(current["time"])[:13]  # both are local to the place, to the hour
        hours = [
            t
            for at, t in zip(hourly["time"], hourly["temperature_2m"], strict=True)
            if at[:13] >= now and t is not None
        ]
        columns = (
            daily[k]
            for k in (
                "time",
                "weather_code",
                "temperature_2m_max",
                "temperature_2m_min",
                "precipitation_probability_max",
            )
        )
        return WeatherView(
            place=label.split(",")[0],
            temperature=current["temperature_2m"],
            code=current["weather_code"],
            text=_describe(current["weather_code"]),
            wind=current.get("wind_speed_10m") or 0,
            hours=hours[:HOURS],
            days=[
                WeatherDay(day=day, code=code, high=high, low=low, rain=rain)
                for day, code, high, low, rain in zip(*columns, strict=True)
            ],
        )
    except (KeyError, TypeError, ValueError):
        return None


class Weather:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    async def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        client = self._client or httpx.AsyncClient(timeout=TIMEOUT_S)
        try:
            response = await client.get(url, params=params)
        except httpx.HTTPError as err:
            raise ToolFailure("The weather service didn't answer.") from err
        finally:
            if self._client is None:
                await client.aclose()
        if response.status_code != 200:
            raise ToolFailure("The weather service didn't answer.")
        data: dict[str, Any] = response.json()
        return data

    async def _locate(self, place: str) -> tuple[float, float, str]:
        # "Paris, France": search the city, then prefer a result whose country/region matches the rest.
        name, _, hint = (p.strip() for p in place.partition(","))
        data = await self._get(GEOCODE_URL, {"name": name, "count": 5, "language": "en", "format": "json"})
        results = data.get("results") or []
        if not results:
            raise ToolFailure(f"I couldn't find a place called {place}.")
        best = results[0]
        if hint:
            for r in results:
                where = " ".join(str(r.get(k) or "") for k in ("country", "country_code", "admin1")).lower()
                if hint.lower() in where:
                    best = r
                    break
        label = ", ".join(str(x) for x in (best.get("name"), best.get("admin1"), best.get("country")) if x)
        return float(best["latitude"]), float(best["longitude"]), label

    async def __call__(self, args: dict[str, Any], ctx: ToolContext) -> str:
        place = str(args.get("place") or ctx.location or "").strip()
        if not place:
            raise ToolFailure("I don't know where Zach is; ask which city.")
        days = max(1, min(MAX_DAYS, int(args.get("days") or 2)))
        lat, lon, label = await self._locate(place)
        data = await self._get(
            FORECAST_URL,
            {
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,weather_code,wind_speed_10m",
                "hourly": "temperature_2m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "timezone": "auto",
                "forecast_days": days,
                "wind_speed_unit": "kmh",
            },
        )
        lines = [f"Weather for {label}."]
        current = data.get("current") or {}
        if current:
            lines.append(
                f"Now: {_describe(current.get('weather_code'))}, {_temp(current.get('temperature_2m'))}, "
                f"wind {round(current.get('wind_speed_10m') or 0)} km/h."
            )
        daily = data.get("daily") or {}
        for i, day in enumerate(daily.get("time") or []):
            when = date.fromisoformat(day)
            rain = (daily.get("precipitation_probability_max") or [None] * (i + 1))[i]
            lines.append(
                f"{when:%A %d %b}: {_describe(daily['weather_code'][i])}, "
                f"high {_temp(daily['temperature_2m_max'][i])}, low {_temp(daily['temperature_2m_min'][i])}"
                + (f", {rain}% chance of rain or snow" if rain is not None else "")
                + "."
            )
        return ToolOutput("\n".join(lines), view=_view(label, current, data.get("hourly") or {}, daily))


def weather_tool(client: httpx.AsyncClient | None = None) -> ToolSpec:
    return ToolSpec(
        name="get_weather",
        outside=False,
        group="get_weather",
        description=(
            "Current weather and the daily forecast (up to 7 days) for a place. Use it for any question "
            "about weather, temperature, rain or snow, including where Zach is now (omit place)."
        ),
        input_schema=INPUT_SCHEMA,
        handler=Weather(client),
        activity="Checking the weather",
    )
