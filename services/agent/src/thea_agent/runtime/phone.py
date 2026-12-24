"""What the phone's context says about right now, as short lines for the live block."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from thea_db.phone_store import Reading

# The phone only speaks up when something changes, so each fact is trusted for as long as it usually lasts.
FRESH = {
    "place": timedelta(hours=12),
    "focus_mode": timedelta(hours=12),
    "movement": timedelta(minutes=30),
    "battery_percent": timedelta(hours=2),
    "charging": timedelta(hours=2),
    "now_playing": timedelta(minutes=15),
}
LOW_BATTERY = 20


def _ago(span: timedelta) -> str:
    minutes = max(int(span.total_seconds() // 60), 0)
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h"


def phone_lines(readings: Mapping[str, Reading], now: datetime) -> list[str]:
    fresh = {k: r for k, r in readings.items() if k in FRESH and now - r.at <= FRESH[k]}

    def value(name: str) -> Any:
        return fresh[name].value if name in fresh else None

    lines = []
    movement, place = value("movement"), fresh.get("place")
    if place and movement == "leaving":
        lines.append(f"just left {place.value}")
    elif place:
        lines.append(f"at {place.value} (since {_ago(now - place.since)} ago)")
    if movement in ("walking", "driving"):
        lines.append(str(movement))
    if value("focus_mode"):
        lines.append(f"focus mode {value('focus_mode')}")
    battery = value("battery_percent")
    if battery is not None and battery <= LOW_BATTERY and not value("charging"):
        lines.append(f"battery {battery}%")
    if value("now_playing"):
        # Not the title: whoever uploaded it chose the words, and this lands in the system prompt.
        lines.append("playing something")
    return [f"Phone: {line}" for line in lines]
