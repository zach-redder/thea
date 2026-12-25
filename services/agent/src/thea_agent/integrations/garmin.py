"""Garmin Connect: Zach's runs, workouts and health from the watch. Read-only.

Uses Garmin's Personal API (developer.garmin.com/gc-developer-program/personal): a key he makes himself,
traded for a token that lasts a day. Why not Strava: its API policy bans giving its data to an AI
(ADR 0022). Only the numbers named here are read; never GPS tracks.
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from thea_agent.integrations.http import Refused, call, call_text
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

GROUP = "garmin_health"
API = "https://personal.connectapi.garmin.com"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"  # noqa: S105 (an address)
KEY_REFUSED = (
    "Garmin refused the key. Keys run out after a year at most, so Zach may need to make a new key at "
    "connect.garmin.com/app/settings/personalApiToken and put it in .env as GARMIN_API_KEY."
)
TOKEN_MARGIN = timedelta(hours=1)
METERS_PER_MILE = 1609.344
PAGE = 99  # Garmin's own default page
MAX_PAGES = 10
MAX_SLEEP_DAYS = 31  # the most Garmin gives in one answer
VO2_BACK = timedelta(days=30)  # it only changes after a run, so the latest can be weeks old
SHOWN = 20
SPLITS = (
    ("fastestSplit_1609", "mile"),
    ("fastestSplit_5000", "5K"),
    ("fastestSplit_10000", "10K"),
    ("fastestSplit_21098", "half marathon"),
    ("fastestSplit_42195", "marathon"),
)

ByDay = dict[date, dict[str, Any]]


def _expires(token: str) -> datetime:
    try:
        body = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return datetime.fromtimestamp(float(claims["exp"]), UTC)
    except (IndexError, KeyError, TypeError, ValueError) as err:
        raise ToolFailure("Garmin sent back something unreadable.") from err


def _by_day(rows: Any) -> ByDay:
    return {date.fromisoformat(r["calendarDate"][:10]): r for r in rows or [] if r and r.get("calendarDate")}


class Garmin:
    def __init__(
        self, key: str | None, http: httpx.AsyncClient, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._key = key
        self._http = http
        self._clock = clock
        self._token: tuple[str, datetime] | None = None
        self._lock = asyncio.Lock()

    @property
    def configured(self) -> bool:
        return bool(self._key)

    async def _bearer(self, refused: str | None = None) -> str:
        """`refused`: a token Garmin just turned down, so not to be used again."""
        async with self._lock:
            if self._token and self._token[0] != refused and self._token[1] - self._clock() > TOKEN_MARGIN:
                return self._token[0]
            headers = {"Authorization": f"ApiKey {self._key}", "Accept": "*/*"}
            url = f"{API}{TOKEN_PATH}"
            token = (
                await call_text(self._http, "Garmin", url, method="POST", headers=headers, denied=KEY_REFUSED)
            ).strip()
            self._token = (token, _expires(token))
            return token

    async def _get(self, path: str, **params: str | int) -> Any:
        async def ask(token: str) -> Any:
            headers = {"Authorization": f"Bearer {token}"}
            return await call(self._http, "Garmin", "GET", f"{API}{path}", params=params, headers=headers)

        token = await self._bearer()
        try:
            return await ask(token)
        except Refused as err:
            if err.status != 401:
                raise
            return await ask(await self._bearer(refused=token))

    async def activities(self, first: date, last: date, *, runs_only: bool = False) -> list[dict[str, Any]]:
        """Newest first."""
        params: dict[str, str | int] = {"startDate": first.isoformat(), "endDate": last.isoformat(), "limit": PAGE}
        if runs_only:
            params["activityType"] = "running"  # trail, treadmill and track runs count as this too
        found: list[dict[str, Any]] = []
        for page in range(MAX_PAGES):
            rows = await self._get("/activitylist-service/activities/search/activities", start=page * PAGE, **params)
            found += rows or []
            if len(rows or []) < PAGE:
                break
        return found

    async def summaries(self, first: date, last: date) -> ByDay:
        path = "/usersummary-service/v2/dailysummaries"
        return _by_day((await self._get(path, startDate=first.isoformat(), endDate=last.isoformat())).get("data"))

    async def sleep(self, first: date, last: date) -> ByDay:
        """By the day he woke up. At most MAX_SLEEP_DAYS at once."""
        path = "/sleep-service/sleep/dailySleepSummariesByDate"
        return _by_day(await self._get(path, startDate=first.isoformat(), endDate=last.isoformat()))

    async def hrv(self, first: date, last: date) -> ByDay:
        return _by_day((await self._get(f"/hrv-service/hrv/daily/{first}/{last}")).get("hrvSummaries"))

    async def vo2_max(self, first: date, last: date) -> dict[date, float]:
        rows = await self._get(f"/metrics-service/metrics/maxmet/daily/{first}/{last}")
        found = _by_day([r.get("generic") for r in rows or []])
        values = {d: v.get("vo2MaxPreciseValue") or v.get("vo2MaxValue") for d, v in found.items()}
        return {d: float(v) for d, v in values.items() if v}


async def whatever_answers(*asked: Awaitable[Any]) -> list[Any]:
    """Each answer, {} for one that failed: a watch without HRV shouldn't hide his steps. Raises if all did."""
    answers = await asyncio.gather(*asked, return_exceptions=True)
    failed = [a for a in answers if isinstance(a, BaseException)]
    for err in failed:
        if len(failed) == len(answers) or not isinstance(err, ToolFailure):
            raise err
    return [{} if isinstance(a, BaseException) else a for a in answers]


def steps(day: Mapping[str, Any]) -> int | None:
    """None when the watch wasn't worn: that isn't a day without walking."""
    return ((day.get("movement") or {}).get("steps") or {}).get("value") or None


def active_minutes(day: Mapping[str, Any]) -> int | None:
    found = day.get("intensityMinutes") or {}
    known = [found[k] for k in ("moderate", "vigorous") if found.get(k) is not None]
    return sum(known) if known else None


def resting_heart_rate(day: Mapping[str, Any]) -> int | None:
    return (day.get("heartRate") or {}).get("restingValue") or None


def worn(day: Mapping[str, Any]) -> bool:
    return bool(steps(day) or resting_heart_rate(day))


def slept_hours(night: Mapping[str, Any]) -> float | None:
    seconds = night.get("sleepTimeSeconds")
    return round(seconds / 3600, 2) if seconds else None


def _time(seconds: float) -> str:
    minutes, s = divmod(round(seconds), 60)
    h, m = divmod(minutes, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def _miles(a: Mapping[str, Any]) -> float:
    return float(a.get("distance") or 0) / METERS_PER_MILE


def _kind(a: Mapping[str, Any]) -> str:
    return str((a.get("activityType") or {}).get("typeKey") or "workout")


def _is_run(a: Mapping[str, Any]) -> bool:
    return "run" in _kind(a)


def _line(a: Mapping[str, Any]) -> str:
    miles, seconds = _miles(a), float(a.get("duration") or 0)
    parts = [f"{miles:.1f} mi in {_time(seconds)}" if miles else _time(seconds)]
    if miles and _is_run(a):
        parts.append(f"{_time(seconds / miles)}/mi")
    if a.get("averageHR"):
        parts.append(f"{a['averageHR']:.0f} bpm")
    if a.get("elevationGain") and miles:
        parts.append(f"{a['elevationGain'] * 3.28084:.0f} ft climbed")
    if a.get("aerobicTrainingEffect"):
        parts.append(f"aerobic effect {a['aerobicTrainingEffect']:.1f} of 5")
    if a.get("pr") or a.get("isPR"):
        parts.append("a personal record")
    name = a.get("activityName") or "Workout"
    return f"{a['startTimeLocal'][:16]} {name} ({_kind(a).replace('_', ' ')}), " + ", ".join(parts)


def _runs(count: int) -> str:
    return f"{count} run" + ("" if count == 1 else "s")


def _progress(runs: list[dict[str, Any]]) -> list[str]:
    weeks: dict[date, list[float]] = defaultdict(list)
    for r in runs:
        day = date.fromisoformat(r["startTimeLocal"][:10])
        weeks[day - timedelta(days=day.weekday())].append(_miles(r))
    lines = ["By week, starting Monday (the first and last may be cut short by the dates asked for):"]
    lines += [f"week of {w}: {sum(m):.1f} mi in {_runs(len(m))}" for w, m in sorted(weeks.items(), reverse=True)]
    best = [(label, min((r[key] for r in runs if r.get(key)), default=None)) for key, label in SPLITS]
    if fastest := [f"{label} {_time(s)}" for label, s in best if s]:
        lines.append("Fastest within these runs: " + ", ".join(fastest))
    return lines


def _health_line(day: date, summary: Mapping[str, Any], night: Mapping[str, Any], hrv: Mapping[str, Any]) -> str | None:
    parts = []
    if walked := steps(summary):
        goal = summary["movement"]["steps"].get("goal")
        parts.append(f"{walked:,} steps" + (f" (goal {goal:,})" if goal else ""))
    if (minutes := active_minutes(summary)) is not None and worn(summary):
        parts.append(f"{minutes} active minutes")
    if hours := slept_hours(night):
        text = f"slept {hours:.1f} h"
        if score := ((night.get("sleepScores") or {}).get("overall") or {}).get("value"):
            text += f", score {score}"
        stages = [(k, night.get(f"{k}SleepSeconds")) for k in ("deep", "rem")]
        if known := [f"{k} {s / 3600:.1f} h" for k, s in stages if s]:
            text += f" ({', '.join(known)})"
        parts.append(text)
    if resting := resting_heart_rate(summary):
        parts.append(f"resting heart rate {resting}")
    if hrv.get("lastNightAvg"):
        status = str(hrv.get("status") or "NONE").lower()
        parts.append(f"HRV {hrv['lastNightAvg']} ms" + (f" ({status})" if status not in ("none", "invalid") else ""))
    # Garmin sends negative levels when there was too little to go on.
    if (stress := (summary.get("stress") or {}).get("avgLevel") or 0) > 0:
        parts.append(f"stress {stress} of 100")
    battery = summary.get("bodyBattery") or {}
    if battery.get("minValue") and battery.get("maxValue"):
        parts.append(f"body battery {battery['minValue']} to {battery['maxValue']}")
    return f"{day}: " + ", ".join(parts) if parts else None


def garmin_tools(garmin: Garmin) -> list[ToolSpec]:
    def period(args: dict[str, Any], ctx: ToolContext, default: int) -> tuple[date, date, int]:
        days = int(args.get("days") or default)
        today = ctx.now.astimezone(ZoneInfo(ctx.timezone) if ctx.timezone else UTC).date()
        return today - timedelta(days=days - 1), today, days

    async def workouts(args: dict[str, Any], ctx: ToolContext) -> str:
        first, today, days = period(args, ctx, 30)
        runs_only = bool(args.get("runs_only"))
        found = await garmin.activities(first, today, runs_only=runs_only)
        if not found:
            return f"No {'runs' if runs_only else 'workouts'} on Garmin in the last {days} days."
        runs = [a for a in found if _is_run(a)]
        lines = [f"Last {days} days: {len(found)} workout{'' if len(found) == 1 else 's'}"]
        if runs:
            lines[0] += f"; {_runs(len(runs))}, {sum(map(_miles, runs)):.1f} mi"
            lines += _progress(runs)
        lines.append(f"The latest {SHOWN}:" if len(found) > SHOWN else "Each one:")
        return "\n".join(lines + [_line(a) for a in found[:SHOWN]])

    async def health(args: dict[str, Any], ctx: ToolContext) -> str:
        first, today, days = period(args, ctx, 7)
        summaries, nights, hrv, vo2 = await whatever_answers(
            garmin.summaries(first, today),
            garmin.sleep(first, today),
            garmin.hrv(first, today),
            garmin.vo2_max(today - VO2_BACK, today),
        )
        window = [today - timedelta(days=n) for n in range(days)]
        lines = [_health_line(d, summaries.get(d, {}), nights.get(d, {}), hrv.get(d, {})) for d in window]
        known = [line for line in lines if line]
        if vo2:
            latest = max(vo2)
            known.append(f"VO2 max: {vo2[latest]:g} (as of {latest})")
        return "\n".join(known) or f"Nothing from the watch in the last {days} days."

    def spec(name: str, description: str, handler: Any, most: int, default: int, **extra: Any) -> ToolSpec:
        about = f"Counting back from today. Default {default}."
        days = {"type": "integer", "minimum": 1, "maximum": most, "description": about}
        return ToolSpec(
            name=name,
            group=GROUP,
            # A workout can carry the name someone else gave it (a downloaded plan). Health is only numbers.
            outside=name == "workouts",
            description=description,
            input_schema={"type": "object", "properties": {"days": days, **extra}},
            handler=handler,
            activity="Checking your watch",
            is_available=lambda: garmin.configured,
        )

    return [
        spec(
            "workouts",
            "Zach's runs and other workouts from the Garmin watch: distance, pace, heart rate, miles per week and "
            "fastest splits. For running progress, ask for enough days to compare (60 to 180).",
            workouts,
            365,
            30,
            runs_only={"type": "boolean", "description": "Leave out everything but runs."},
        ),
        spec(
            "watch_health",
            "Zach's health from the Garmin watch, day by day: steps, sleep and its score, resting heart rate, HRV, "
            "stress, body battery, and VO2 max. Live, so today's steps are up to the watch's last sync. "
            "For averages and longer trends use get_stats.",
            health,
            MAX_SLEEP_DAYS,
            7,
        ),
    ]
