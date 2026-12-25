"""Google Calendar: what's on, and adding events once Zach says yes. Primary calendar only.

Events are outside content (anyone can send an invite), so titles reach the model only through the
tool, whose output is fenced. The background sync publishes busy times without titles.
Times the model gives are always Zach's local time; the schema refuses offsets so there's no guessing.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.integrations.oauth import CALENDAR
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolOutput, ToolSpec
from thea_agent.tools.views import AgendaEvent, AgendaView
from thea_db.awareness_store import AwarenessStore
from thea_db.db import transaction
from thea_db.repositories import config_repo, tool_repo

EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GROUP = "calendar_manage"
TIMEOUT_S = 10.0
MAX_EVENTS = 60
MOST_SHOWN = 6  # on the screen
MAX_DAYS = 31
DEFAULT_LENGTH = timedelta(hours=1)
LOOKAHEAD = timedelta(hours=24)
SYNC_TTL_S = 45 * 60  # three missed 15-minute syncs and it goes quiet
MAX_REMEMBERED, MAX_TITLE_CHARS = 8, 50  # a day of events in one memory
MAX_BUSY_LINES = 7  # the store keeps 8 per source; the last says how many more


class Tokens(Protocol):
    async def access_token(self, integration: str) -> str: ...


class AppTokens(Tokens, Protocol):
    def client_id(self, integration: str) -> str: ...


@dataclass(frozen=True)
class Event:
    title: str
    start: datetime | date  # a plain date means all day
    end: datetime | date  # for all-day events, the day after the last one (Google's convention)
    location: str | None
    declined: bool
    free: bool  # shown on the calendar but doesn't block the time
    own: bool = False  # a one-off event only Zach could have written: not an invite, not made from an email


def _zone(name: str | None) -> tzinfo:
    return ZoneInfo(name) if name else UTC


def _when(raw: dict[str, Any]) -> datetime | date:
    if "dateTime" in raw:
        return datetime.fromisoformat(str(raw["dateTime"]).replace("Z", "+00:00"))
    return date.fromisoformat(str(raw["date"]))


def _own(item: dict[str, Any]) -> bool:
    """No other guests either: booking tools add events as Zach, titled with whatever the guest typed."""
    return (
        all((item.get(role) or {}).get("self") is True for role in ("creator", "organizer"))
        and item.get("eventType", "default") == "default"
        and not item.get("recurringEventId")
        and not item.get("guestsCanModify")
        and not item.get("attendeesOmitted")
        and all(a.get("self") for a in item.get("attendees") or [])
    )


def _event(item: dict[str, Any]) -> Event:
    me: dict[str, Any] = next((a for a in item.get("attendees") or [] if a.get("self")), {})
    return Event(
        title=str(item.get("summary") or "(no title)"),
        start=_when(item["start"]),
        end=_when(item["end"]),
        location=item.get("location"),
        declined=me.get("responseStatus") == "declined",
        free=item.get("transparency") == "transparent",
        own=_own(item),
    )


class GoogleCalendar:
    def __init__(self, tokens: Tokens, http: httpx.AsyncClient) -> None:
        self._tokens = tokens
        self._http = http

    async def _send(self, method: str, **kwargs: Any) -> dict[str, Any]:
        token = await self._tokens.access_token(CALENDAR)
        try:
            response = await self._http.request(
                method, EVENTS_URL, headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT_S, **kwargs
            )
        except httpx.HTTPError as err:
            raise ToolFailure("Google Calendar didn't answer.") from err
        if response.status_code == 401:
            raise ToolFailure("Google no longer accepts the sign-in; Zach needs to reconnect it in Settings.")
        if response.status_code == 403:
            raise ToolFailure("Google refused that: the Calendar API may be off for the project, or over its limit.")
        if response.status_code >= 400:
            raise ToolFailure(f"That didn't work: Google Calendar returned {response.status_code}.")
        data: dict[str, Any] = response.json()
        return data

    async def events(self, time_min: datetime, time_max: datetime, query: str | None = None) -> list[Event]:
        """Events overlapping the window, earliest first, with recurring ones expanded. At most MAX_EVENTS + 1."""
        params: dict[str, str | int] = {
            "timeMin": time_min.isoformat(),
            "timeMax": time_max.isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": MAX_EVENTS + 1,  # one extra shows that the list was cut
        }
        if query:
            params["q"] = query
        data = await self._send("GET", params=params)
        return [_event(i) for i in data.get("items") or [] if i.get("status") != "cancelled" and "start" in i]

    async def create(self, body: dict[str, Any]) -> str:
        return str((await self._send("POST", json=body)).get("htmlLink", ""))


def _clock_time(t: datetime) -> str:
    return f"{t.hour % 12 or 12}:{t:%M} {'AM' if t.hour < 12 else 'PM'}"


def _short_day(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def _span(start: datetime | date, end: datetime | date, tz: tzinfo | None) -> tuple[date, str]:
    """The local day it starts, and its times: "3:00 PM to 4:00 PM", "all day"."""
    if isinstance(start, datetime) and isinstance(end, datetime):
        if tz is not None:
            start, end = start.astimezone(tz), end.astimezone(tz)
        other_day = f" ({_short_day(end)})" if end.date() != start.date() else ""
        return start.date(), f"{_clock_time(start)} to {_clock_time(end)}{other_day}"
    last = end - timedelta(days=1)
    return start, "all day" + (f" until {_short_day(last)}" if last > start else "")


def render_events(events: Sequence[Event], first: date, days: int, tz: tzinfo) -> str:
    last = first + timedelta(days=days - 1)
    window = f"{_short_day(first)} {first.year}" + (f" to {_short_day(last)} {last.year}" if days > 1 else "")
    if not events:
        return f"Nothing on the calendar for {window}."
    lines = [f"Calendar for {window}, local times."]
    heading: date | None = None
    for e in events[:MAX_EVENTS]:
        day, times = _span(e.start, e.end, tz)
        if day != heading:
            heading = day
            lines.append(f"{day:%A} {day.day} {day:%b} {day.year}")
        notes = "".join([" (declined)" if e.declined else "", " (marked free)" if e.free else ""])
        lines.append(f"- {times}: {e.title}{notes}" + (f", at {e.location}" if e.location else ""))
    if len(events) > MAX_EVENTS:
        lines.append(f"Only the first {MAX_EVENTS} are shown; ask for fewer days to see the rest.")
    return "\n".join(lines)


def awareness_lines(events: Sequence[Event], now: datetime, timezone: str | None) -> list[str]:
    """Busy times only. These ride in the system prompt, so no titles: an invite's title is outside text."""
    tz = _zone(timezone)

    def begins(e: Event) -> datetime:
        return e.start if isinstance(e.start, datetime) else datetime.combine(e.start, time(), tz)

    lines = []
    for e in sorted((e for e in events if not e.declined and not e.free), key=begins):
        day, times = _span(e.start, e.end, tz)
        kind = "busy" if isinstance(e.start, datetime) else "an event"
        lines.append(f"Calendar: {_short_day(day)} {day.year}, {times}: {kind}")
    if not lines:
        return ["Calendar: nothing in the next 24 hours"]
    if len(lines) > MAX_BUSY_LINES:
        lines = [*lines[:MAX_BUSY_LINES], f"Calendar: {len(lines) - MAX_BUSY_LINES} more in the next 24 hours"]
    return lines


class CalendarSync:
    source = "calendar"

    def __init__(
        self, calendar: GoogleCalendar, awareness: AwarenessStore, session_factory: sessionmaker[Session]
    ) -> None:
        self._calendar = calendar
        self._awareness = awareness
        self._factory = session_factory

    def _read(self) -> tuple[bool, str | None]:
        with transaction(self._factory) as session:
            group = tool_repo.tool_groups(session).get(GROUP)
            config = config_repo.get_config(session)
        return group is not None and group.enabled and group.connected, config.timezone if config else None

    async def run(self, now: datetime) -> None:
        on, timezone = await asyncio.to_thread(self._read)
        if not on:
            await self._awareness.clear(self.source)
            return
        events = await self._calendar.events(now, now + LOOKAHEAD)
        await self._awareness.publish(self.source, awareness_lines(events, now, timezone), at=now, ttl_s=SYNC_TTL_S)


class OwnEvents:
    """What EventSync remembers from the calendar: that day's events, by the titles Zach gave them."""

    source = "calendar"
    group = GROUP
    needs_connection = True
    configured = True

    def __init__(self, calendar: GoogleCalendar) -> None:
        self._calendar = calendar

    async def on_day(self, begin: datetime, end: datetime) -> str | None:
        def starts_here(e: Event) -> bool:
            return e.start >= begin if isinstance(e.start, datetime) else e.start == begin.date()

        events = await self._calendar.events(begin, end)
        titles = [e.title[:MAX_TITLE_CHARS] for e in events if e.own and not e.declined and starts_here(e)]
        if not titles:
            return None
        more = f"; and {len(titles) - MAX_REMEMBERED} more" if len(titles) > MAX_REMEMBERED else ""
        return f"On the calendar: {'; '.join(titles[:MAX_REMEMBERED])}{more}."


_DATE = r"\d{4}-\d{2}-\d{2}"
_DATE_OR_LOCAL_TIME = rf"^{_DATE}(T\d{{2}}:\d{{2}})?$"

READ_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "start_date": {
            "type": "string",
            "pattern": f"^{_DATE}$",
            "description": "First day, YYYY-MM-DD. Default today.",
        },
        "days": {"type": "integer", "minimum": 1, "maximum": MAX_DAYS, "description": "How many days (default 1)."},
        "query": {"type": "string", "maxLength": 200, "description": "Only events matching these words."},
    },
}

CREATE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "minLength": 1, "maxLength": 300},
        "start": {
            "type": "string",
            "pattern": _DATE_OR_LOCAL_TIME,
            "description": "Zach's local time, YYYY-MM-DDTHH:MM, or YYYY-MM-DD for an all-day event.",
        },
        "end": {
            "type": "string",
            "pattern": _DATE_OR_LOCAL_TIME,
            "description": "Same form as start. Default: one hour later, or the same day. All-day: the last day.",
        },
        "location": {"type": "string", "maxLength": 300},
        "notes": {"type": "string", "maxLength": 4000},
    },
    "required": ["title", "start"],
}


def _parse_span(args: dict[str, Any]) -> tuple[datetime | date, datetime | date]:
    """Local start and end as Google wants them (an all-day end is the day after the last)."""
    raw_start, raw_end = str(args["start"]), args.get("end")
    timed = "T" in raw_start
    if raw_end is not None and ("T" in str(raw_end)) != timed:
        raise ToolFailure("Start and end must both have times, or both be dates.")
    try:
        if timed:
            start = datetime.fromisoformat(raw_start)
            end = datetime.fromisoformat(str(raw_end)) if raw_end else start + DEFAULT_LENGTH
            if end <= start:
                raise ToolFailure("The end has to be after the start.")
            return start, end
        first = date.fromisoformat(raw_start)
        last = date.fromisoformat(str(raw_end)) if raw_end else first
    except ValueError as err:
        raise ToolFailure("That isn't a real date or time.") from err
    if last < first:
        raise ToolFailure("The end has to be after the start.")
    return first, last + timedelta(days=1)


def _summary(args: dict[str, Any]) -> str:
    day, times = _span(*_parse_span(args), None)
    return f'Add "{args["title"]}" to the calendar, {_short_day(day)} {day.year}, {times}'


def day_window(args: dict[str, Any], ctx: ToolContext) -> tuple[date, int, tzinfo, datetime, datetime]:
    """(first day, how many, zone, begin, end) for READ_SCHEMA arguments."""
    tz = _zone(ctx.timezone)
    days = int(args.get("days") or 1)
    try:
        first = date.fromisoformat(args["start_date"]) if args.get("start_date") else ctx.now.astimezone(tz).date()
    except ValueError as err:
        raise ToolFailure("That isn't a real date.") from err
    # Local midnights, each with its own offset, so a day is right across a clock change.
    begin = datetime.combine(first, time(), tz)
    return first, days, tz, begin, datetime.combine(first + timedelta(days=days), time(), tz)


def calendar_tools(calendar: GoogleCalendar) -> list[ToolSpec]:
    async def read(args: dict[str, Any], ctx: ToolContext) -> str:
        first, days, tz, begin, until = day_window(args, ctx)
        events = await calendar.events(begin, until, args.get("query"))
        going = [e for e in events if not e.declined][:MOST_SHOWN]
        view = AgendaView(
            events=[
                AgendaEvent(title=e.title, start=e.start, end=e.end, all_day=not isinstance(e.start, datetime))
                for e in going
            ]
        )
        return ToolOutput(render_events(events, first, days, tz), view=view if going else None)

    async def create(args: dict[str, Any], ctx: ToolContext) -> str:
        start, end = _parse_span(args)

        def moment(value: datetime | date) -> dict[str, str]:
            if isinstance(value, datetime):
                return {"dateTime": value.isoformat(), "timeZone": ctx.timezone or "UTC"}
            return {"date": value.isoformat()}

        body: dict[str, Any] = {"summary": args["title"], "start": moment(start), "end": moment(end)}
        if args.get("location"):
            body["location"] = args["location"]
        if args.get("notes"):
            body["description"] = args["notes"]
        return f"Added to the calendar: {await calendar.create(body)}"

    return [
        ToolSpec(
            name="calendar_events",
            outside=True,
            group=GROUP,
            description=(
                "What's on Zach's Google Calendar for a day or range of days. Use it for anything about his "
                "schedule, plans, free time or conflicts."
            ),
            input_schema=READ_SCHEMA,
            handler=read,
            activity="Checking your calendar",
            needs_connection=True,
        ),
        ToolSpec(
            name="calendar_create_event",
            group=GROUP,
            description=(
                "Add an event to Zach's own calendar (it can't invite people). Tell him the day and time you added."
            ),
            input_schema=CREATE_SCHEMA,
            handler=create,
            writes=True,
            act_then_tell=True,
            wary=True,
            activity="Adding to your calendar",
            summarize=_summary,
            needs_connection=True,
        ),
    ]
