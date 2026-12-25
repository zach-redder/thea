"""Garmin: runs, health and its short-lived tokens. Synthetic data; field names from Garmin's own API spec."""

import base64
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from connector_fakes import CTX, FakeService, by_name

from thea_agent.integrations.garmin import Garmin, garmin_tools
from thea_agent.tools.registry import ToolFailure

TOKEN = "POST /personalapitoken-service/personal-api/personal-api-key/token"
RUNS = "GET /activitylist-service/activities/search/activities"
DAYS = "GET /usersummary-service/v2/dailysummaries"
SLEEP = "GET /sleep-service/sleep/dailySleepSummariesByDate"
HRV = "GET /hrv-service/hrv/daily/2026-12-18/2026-12-24"
VO2 = "GET /metrics-service/metrics/maxmet/daily/2026-11-24/2026-12-24"


def token(hours: float = 24, now: datetime = CTX.now) -> str:
    claims = json.dumps({"exp": (now + timedelta(hours=hours)).timestamp()}).encode()
    return f"h.{base64.urlsafe_b64encode(claims).decode().rstrip('=')}.s"


def activity(day: str, miles: float, minutes: float, kind: str = "running", **more: Any) -> dict[str, Any]:
    return {
        "activityName": "Morning Run",
        "startTimeLocal": f"{day} 07:15:00",
        "activityType": {"typeKey": kind},
        "distance": miles * 1609.344,
        "duration": minutes * 60,
        **more,
    }


HEALTH: dict[str, Any] = {
    TOKEN: token(),
    DAYS: {
        "data": [
            {
                "calendarDate": "2026-12-24",
                "movement": {"steps": {"value": 9100, "goal": 8000}},
                "heartRate": {"restingValue": 51},
                "intensityMinutes": {"moderate": 20, "vigorous": 15},
                "stress": {"avgLevel": 28},
                "bodyBattery": {"minValue": 22, "maxValue": 91},
            },
            {"calendarDate": "2026-12-23", "movement": {"steps": {"value": 0}}, "heartRate": None},
        ]
    },
    SLEEP: [
        {
            "calendarDate": "2026-12-24",
            "sleepTimeSeconds": 27000,
            "deepSleepSeconds": 5400,
            "remSleepSeconds": 3600,
            "sleepScores": {"overall": {"value": 82}},
        }
    ],
    HRV: {"hrvSummaries": [{"calendarDate": "2026-12-24", "lastNightAvg": 64, "status": "BALANCED"}]},
    VO2: [{"generic": {"calendarDate": "2026-12-20", "vo2MaxPreciseValue": 51.3}}, {"generic": None}],
}


def garmin(fake: FakeService) -> Garmin:
    return Garmin("key", fake.http, clock=lambda: CTX.now)


async def test_runs_show_distance_pace_heart_rate_and_weekly_totals() -> None:
    runs = [
        activity("2026-12-23", 6, 51, averageHR=151.0, pr=True, fastestSplit_5000=1500.0),
        activity("2026-12-21", 3, 27, "trail_running", fastestSplit_5000=1560.0),
        activity("2026-12-15", 4, 36),
    ]
    fake = FakeService({TOKEN: token(), RUNS: runs})
    text = await by_name(garmin_tools(garmin(fake)))["workouts"].handler({"runs_only": True, "days": 30}, CTX)
    assert "3 runs, 13.0 mi" in text
    assert "6.0 mi in 51:00, 8:30/mi, 151 bpm, a personal record" in text
    assert "week of 2026-12-21: 9.0 mi in 2 runs" in text and "week of 2026-12-14: 4.0 mi in 1 run" in text
    assert "5K 25:00" in text  # the fastest one, not the latest
    asked = fake.seen[-1].url.params
    assert (
        asked["activityType"] == "running" and asked["startDate"] == "2026-11-25" and asked["endDate"] == "2026-12-24"
    )


async def test_other_workouts_dont_need_a_distance() -> None:
    lift = {**activity("2026-12-22", 0, 40, "strength_training"), "distance": None, "activityName": "Strength"}
    fake = FakeService({TOKEN: token(), RUNS: [lift]})
    text = await by_name(garmin_tools(garmin(fake)))["workouts"].handler({}, CTX)
    assert "Strength (strength training), 40:00" in text and "mi" not in text.split("Strength (")[1]
    assert "activityType" not in fake.seen[-1].url.params


async def test_no_workouts_says_so() -> None:
    fake = FakeService({TOKEN: token(), RUNS: []})
    tool = by_name(garmin_tools(garmin(fake)))["workouts"]
    assert "No runs" in await tool.handler({"runs_only": True}, CTX)


async def test_health_reads_each_day_and_never_calls_an_unworn_watch_zero_steps() -> None:
    fake = FakeService(HEALTH)
    text = await by_name(garmin_tools(garmin(fake)))["watch_health"].handler({}, CTX)
    for part in ("9,100 steps", "goal 8,000", "resting heart rate 51", "35 active minutes", "stress 28"):
        assert part in text
    assert "body battery 22 to 91" in text and "slept 7.5 h, score 82" in text and "HRV 64 ms (balanced)" in text
    assert "VO2 max: 51.3" in text
    assert "2026-12-23" not in text


async def test_one_missing_piece_doesnt_hide_the_rest() -> None:
    fake = FakeService({k: v for k, v in HEALTH.items() if k not in (HRV, VO2)})
    text = await by_name(garmin_tools(garmin(fake)))["watch_health"].handler({}, CTX)
    assert "9,100 steps" in text and "HRV" not in text


async def test_a_refused_key_says_what_to_do_without_leaking() -> None:
    fake = FakeService({}, status=401)
    with pytest.raises(ToolFailure, match="new key") as err:
        await by_name(garmin_tools(garmin(fake)))["watch_health"].handler({}, CTX)
    assert "secret detail" not in str(err.value)


async def test_the_key_is_only_ever_traded_for_a_token_which_is_reused() -> None:
    fake = FakeService({TOKEN: token(), RUNS: []})
    source = garmin(fake)
    await source.activities(CTX.now.date(), CTX.now.date())
    await source.activities(CTX.now.date(), CTX.now.date())
    assert [r.method for r in fake.seen] == ["POST", "GET", "GET"]
    assert fake.seen[0].headers["Authorization"] == "ApiKey key"
    assert all(r.headers["Authorization"] == f"Bearer {token()}" for r in fake.seen[1:])
    assert all("key=" not in str(r.url) for r in fake.seen)


async def test_a_token_about_to_run_out_is_replaced() -> None:
    fake = FakeService({TOKEN: token(hours=0.5), RUNS: []})
    source = garmin(fake)
    await source.activities(CTX.now.date(), CTX.now.date())
    await source.activities(CTX.now.date(), CTX.now.date())
    assert [r.method for r in fake.seen] == ["POST", "GET", "POST", "GET"]


async def test_a_token_garmin_cancelled_early_is_replaced_once() -> None:
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.method)
        if request.method == "POST":
            return httpx.Response(200, text=token())
        return httpx.Response(401) if asked.count("GET") == 1 else httpx.Response(200, json=[])

    source = Garmin("key", httpx.AsyncClient(transport=httpx.MockTransport(answer)), clock=lambda: datetime.now(UTC))
    assert await source.activities(CTX.now.date(), CTX.now.date()) == []
    assert asked == ["POST", "GET", "POST", "GET"]


async def test_a_long_history_is_read_page_by_page() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, text=token())
        size = 99 if request.url.params["start"] == "0" else 1
        return httpx.Response(200, json=[activity("2026-12-01", 1, 9)] * size)

    source = Garmin("key", httpx.AsyncClient(transport=httpx.MockTransport(answer)), clock=lambda: CTX.now)
    assert len(await source.activities(CTX.now.date() - timedelta(days=300), CTX.now.date())) == 100


def test_nothing_is_offered_without_a_key() -> None:
    assert not any(t.is_available() for t in garmin_tools(Garmin(None, httpx.AsyncClient())))
