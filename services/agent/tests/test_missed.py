"""What happened while he was away, put together from what's connected."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any

from thea_agent.integrations.google_calendar import Event
from thea_agent.integrations.home_assistant import Device
from thea_agent.runtime.jobs import Job
from thea_agent.runtime.missed import bring_up_lights, missed, on_the_calendar
from thea_agent.tools.registry import ToolFailure

NOW = datetime(2026, 12, 28, 22, 0, tzinfo=UTC)  # 17:00 in New York
SINCE = NOW - timedelta(hours=8)
HOUR = timedelta(hours=1)


def event(title: str, start: datetime | date, *, declined: bool = False) -> Event:
    end = start + HOUR if isinstance(start, datetime) else start + timedelta(days=1)
    return Event(title=title, start=start, end=end, location=None, declined=declined, free=False)


def job(title: str, **more: Any) -> Job:
    return Job(title=title, task="x", session_id=1, careful=False, started_at=SINCE - HOUR, **more)


def mail(sender: str, subject: str, **headers: str) -> dict[str, Any]:
    named = {"From": sender, "Subject": subject, **headers}
    return {"id": "1", "payload": {"headers": [{"name": k, "value": v} for k, v in named.items()]}}


async def look(**given: Any) -> list[str]:
    async def nothing(*_: Any) -> list[Any]:
        return []

    sources: dict[str, Any] = {"events": nothing, "mail": nothing, "reminders": nothing, "broken": nothing}
    sources |= {k: v for k, v in given.items() if k in sources}
    return await missed(
        SINCE,
        NOW,
        timezone="America/New_York",
        imperial=True,
        jobs=given.get("jobs", []),
        **sources,
    )


async def test_everything_connected_has_its_say_and_only_what_is_new() -> None:
    async def events(begin: datetime, end: datetime) -> list[Event]:
        return [
            event("Standup", NOW - 3 * HOUR),
            event("Skipped", NOW - 2 * HOUR, declined=True),
            event("Dinner", NOW + 2 * HOUR),
            event("Late film", NOW + 5 * HOUR),
        ]

    async def reminders() -> list[tuple[str, datetime]]:
        return [("Call the bank", NOW - HOUR), ("Old one", SINCE - HOUR), ("Later", NOW + HOUR)]

    async def letters(since: datetime) -> list[dict[str, Any]]:
        return [
            mail("Dana Fox <dana@example.com>", "Keys for the studio"),
            mail("Shop <news@example.com>", "Sale", **{"List-Unsubscribe": "<x>"}),
        ]

    async def broken() -> list[str]:
        return ["Spotify"]

    lines = await look(
        events=events,
        reminders=reminders,
        mail=letters,
        broken=broken,
        jobs=[
            job("Compare desks", state="done", report="The oak one.", ended_at=NOW - HOUR),
            job("Before", state="done", ended_at=SINCE - HOUR),
            job("Still going"),
            job("Hidden", state="done", ended_at=NOW - HOUR, private=True),
        ],
    )
    said = "\n".join(lines)
    for expected in ("Compare desks", "oak one", "Call the bank", "Standup", "Dinner", "7:00 PM", "Dana", "Keys"):
        assert expected in said, expected
    assert "Spotify" in said
    for wrong in ("Skipped", "Late film", "Old one", "Later", "Sale", "Before", "Still going", "Hidden"):
        assert wrong not in said, wrong


async def test_one_that_fails_or_hangs_does_not_cost_the_rest() -> None:
    async def fails(*_: Any) -> list[Any]:
        raise ToolFailure("no network")

    async def hangs(*_: Any) -> list[Any]:
        await asyncio.sleep(60)
        return []

    async def reminders() -> list[tuple[str, datetime]]:
        return [("Call the bank", NOW - HOUR)]

    async with asyncio.timeout(5):
        lines = await look(events=fails, mail=hangs, reminders=reminders)
    assert len(lines) == 1 and "Call the bank" in lines[0]


async def test_the_days_ahead_for_what_is_on_the_screen_to_clash_with() -> None:
    found = on_the_calendar([event("Dentist", NOW + 20 * HOUR), event("Trip", date(2026, 12, 30))], "UTC")
    assert found == ["Tuesday 29 December at 18:00: Dentist", "Wednesday 30 December, all day: Trip"]


class House:
    def __init__(self, **states: str) -> None:
        self.states, self.done = states, []  # type: ignore[var-annotated]

    async def devices(self) -> list[Device]:
        return [Device(k.replace("_", ".", 1), k, None, s, {}) for k, s in self.states.items()]

    async def act(self, ids: Any, action: str, data: dict[str, Any], *, secure: bool) -> list[Device]:
        self.done.append((list(ids), action, data, secure))
        return []


async def test_lights_come_up_only_if_none_is_on() -> None:
    dark = House(light_desk="off", light_bed="off", light_gone="unavailable", switch_fan="off")
    await bring_up_lights(dark, 30)
    assert dark.done == [(["light.desk", "light.bed"], "turn_on", {"brightness_pct": 30}, False)]
    for house in (House(light_desk="on", light_bed="off"), House(switch_fan="off")):
        await bring_up_lights(house, 80)
        assert house.done == []
