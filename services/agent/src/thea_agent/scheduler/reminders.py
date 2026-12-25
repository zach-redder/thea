"""Reminders and timers: set by THEA, delivered by Web Push, ticked off on the Today page.

They live in Postgres, so a restart loses nothing: whatever came due while the server was off goes
out when it's back. An unreachable phone is retried for an hour; after that the reminder still waits
on the Today page, where every reminder stays until it's ticked off.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.push import Note
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import reminder_repo
from thea_db.repositories.reminder_repo import Reminder

GROUP = "reminders"
MAX_OPEN = 100
FURTHEST = timedelta(days=366)
RETRY_EVERY = timedelta(minutes=1)
RETRY_FOR = timedelta(hours=1)
PUSH_TTL_S = 4 * 60 * 60  # a phone that was off still gets it, unless half the day has gone


class ReminderError(ToolFailure):
    """Something about the request; the message is for Zach."""


class CanNotify(Protocol):
    async def notify(self, note: Note, *, ttl_s: int) -> int: ...


class ReminderBook:
    def __init__(self, session_factory: sessionmaker[Session], notifier: CanNotify) -> None:
        self._factory = session_factory
        self._notifier = notifier

    async def add(self, text: str, due_at: datetime, now: datetime) -> Reminder:
        def run() -> Reminder:
            with transaction(self._factory) as session:
                if reminder_repo.count_open(session) >= MAX_OPEN:
                    raise ReminderError(f"There are already {MAX_OPEN} open reminders. Clear some first.")
                return reminder_repo.add(session, text, due_at, at=now)

        return await asyncio.to_thread(run)

    async def open(self) -> list[Reminder]:
        def run() -> list[Reminder]:
            with transaction(self._factory) as session:
                return reminder_repo.open_reminders(session)

        return await asyncio.to_thread(run)

    async def clear(self, reminder_id: int, now: datetime) -> bool:
        def run() -> bool:
            with transaction(self._factory) as session:
                return reminder_repo.finish(session, reminder_id, at=now)

        return await asyncio.to_thread(run)

    async def fire(self, now: datetime) -> None:
        """Tell about everything that's due."""

        def claim() -> list[Reminder]:
            with transaction(self._factory) as session:
                return reminder_repo.claim_due(session, now, retry_at=now + RETRY_EVERY)

        due = await asyncio.to_thread(claim)
        if not due:
            return

        async def tell(reminder: Reminder) -> bool:
            note = Note("Reminder", reminder.text, url="/today", tag=f"reminder-{reminder.id}")
            return await self._notifier.notify(note, ttl_s=PUSH_TTL_S) > 0

        reached = await asyncio.gather(*(tell(r) for r in due))
        finished = [r.id for r, ok in zip(due, reached, strict=True) if ok or now - r.due_at >= RETRY_FOR]
        if finished:

            def settle() -> None:
                with transaction(self._factory) as session:
                    reminder_repo.told(session, finished)

            await asyncio.to_thread(settle)


def _zone(ctx: ToolContext) -> ZoneInfo:
    return ZoneInfo(ctx.timezone or "UTC")


def _when(moment: datetime, tz: ZoneInfo) -> str:
    local = moment.astimezone(tz)
    return f"{local:%a} {local.day} {local:%b, %H:%M}"


def _due(args: dict[str, Any], ctx: ToolContext) -> datetime:
    at, minutes = args.get("at"), args.get("in_minutes")
    if (at is None) == (minutes is None):
        raise ReminderError("A reminder needs either a time or a number of minutes.")
    if minutes is not None:
        due = ctx.now + timedelta(minutes=float(minutes))
    else:
        try:
            local = datetime.fromisoformat(str(at))
        except ValueError as err:
            raise ReminderError("That isn't a real date and time.") from err
        due = (local if local.tzinfo else local.replace(tzinfo=_zone(ctx))).astimezone(UTC)
    if due <= ctx.now:
        raise ReminderError(f"That time has already passed; it's {_when(ctx.now, _zone(ctx))} now.")
    if due - ctx.now > FURTHEST:
        raise ReminderError("That's more than a year away. A calendar event suits it better.")
    return due


def reminder_tools(book: ReminderBook) -> list[ToolSpec]:
    def line(reminder: Reminder, ctx: ToolContext) -> str:
        late = " (already due)" if reminder.due_at <= ctx.now else ""
        return f"#{reminder.id} {_when(reminder.due_at, _zone(ctx))}{late}: {reminder.text}"

    async def show(args: dict[str, Any], ctx: ToolContext) -> str:
        return "\n".join(line(r, ctx) for r in await book.open()) or "No reminders are set."

    async def set_(args: dict[str, Any], ctx: ToolContext) -> str:
        text = " ".join(str(args["text"]).split())
        return f"Set. {line(await book.add(text, _due(args, ctx), ctx.now), ctx)}"

    async def clear(args: dict[str, Any], ctx: ToolContext) -> str:
        said = str(args["reminder"]).strip().lower()
        current = await book.open()
        matches = [r for r in current if said == f"#{r.id}"] or [r for r in current if said in r.text.lower()]
        if len(matches) != 1:
            choices = "\n".join(line(r, ctx) for r in matches or current)
            raise ReminderError(f"Which one?\n{choices}" if choices else "No reminders are set.")
        await book.clear(matches[0].id, ctx.now)
        return f"Cleared: {matches[0].text}"

    return [
        ToolSpec(
            name="reminder_set",
            group=GROUP,
            description=(
                "Set a one-time reminder or timer for Zach; it arrives as a notification on his phone. "
                "Give `at` for a time of day or date, or `in_minutes` for a timer, not both."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 150,
                        "pattern": r"\S",
                        "description": "What the notification says: 'Call the bank', 'Pasta timer'.",
                    },
                    "at": {
                        "type": "string",
                        "pattern": r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$",
                        "description": "Zach's local time, YYYY-MM-DDTHH:MM.",
                    },
                    "in_minutes": {
                        "type": "number",
                        "exclusiveMinimum": 0,
                        "maximum": 527040,
                        "description": "From now; 0.5 is thirty seconds.",
                    },
                },
                "required": ["text"],
            },
            handler=set_,
            writes=True,
            act_then_tell=True,
            activity="Setting a reminder",
        ),
        ToolSpec(
            name="reminders_list",
            outside=False,
            group=GROUP,
            description="Zach's open reminders and timers, soonest first.",
            input_schema={"type": "object", "properties": {}},
            handler=show,
            activity="Looking at your reminders",
        ),
        ToolSpec(
            name="reminder_clear",
            group=GROUP,
            description="Cancel a reminder or timer, or tick it off once Zach has done it.",
            input_schema={
                "type": "object",
                "properties": {
                    "reminder": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 150,
                        "pattern": r"\S",
                        "description": "Words from it, or its number like #4.",
                    }
                },
                "required": ["reminder"],
            },
            handler=clear,
            writes=True,
            act_then_tell=True,
            activity="Clearing a reminder",
        ),
    ]
