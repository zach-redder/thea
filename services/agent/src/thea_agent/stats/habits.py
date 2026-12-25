"""Habits: list, add, check off. One HabitBook serves both the dashboard and THEA's tools."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.stats.aggregators import DONE, MISSED, SKIPPED, HabitStats, habit_stats, parse_frequency
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import config_repo, habit_repo
from thea_db.repositories.habit_repo import HabitRow

GROUP = "habits"
ANYTIME = "anytime"
HISTORY = timedelta(days=400)  # streaks are counted within this
BACKFILL_DAYS = 7
FREQUENCIES = "daily, weekdays, weekends, weekly, 3 times a week, days like mon, wed, fri, or anytime"


class HabitError(ToolFailure):
    """Something about the request; the message is for Zach."""


class UnknownHabit(HabitError):
    def __init__(self) -> None:
        super().__init__("There's no habit like that.")


@dataclass(frozen=True)
class Habit:
    id: int
    name: str
    category: str | None
    frequency: str | None
    stats: HabitStats


def zone(session: Session) -> ZoneInfo:
    config = config_repo.get_config(session)
    return ZoneInfo((config.timezone if config else None) or "UTC")


def _views(session: Session, rows: list[HabitRow], today: date) -> list[Habit]:
    logs = habit_repo.logs(session, [r.id for r in rows], since=today - HISTORY)
    return [
        Habit(
            r.id, r.name, r.category, r.frequency, habit_stats(parse_frequency(r.frequency), logs.get(r.id, {}), today)
        )
        for r in rows
    ]


class HabitBook:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._factory = session_factory

    async def all(self, now: datetime) -> list[Habit]:
        def run() -> list[Habit]:
            with transaction(self._factory) as session:
                return _views(session, habit_repo.list_habits(session), now.astimezone(zone(session)).date())

        return await asyncio.to_thread(run)

    async def log(
        self, habit_id: int, status: str | None, now: datetime, *, day: date | None = None, notes: str | None = None
    ) -> Habit:
        def run() -> Habit:
            with transaction(self._factory) as session:
                row = habit_repo.get_habit(session, habit_id, lock=True)
                if row is None or not row.active:
                    raise UnknownHabit
                today = now.astimezone(zone(session)).date()
                on = day or today
                if not today - timedelta(days=BACKFILL_DAYS) <= on <= today:
                    raise HabitError("Only today and the last week can be changed.")
                habit_repo.set_log(session, row.id, on, status, notes, now)
                return _views(session, [row], today)[0]

        return await asyncio.to_thread(run)

    async def add(self, name: str, frequency: str, now: datetime, *, category: str | None = None) -> Habit:
        name, frequency = " ".join(name.split()), " ".join(frequency.lower().split())
        if frequency != ANYTIME and not parse_frequency(frequency).scheduled:
            raise HabitError(f"How often has to be one of: {FREQUENCIES}.")

        def run() -> Habit:
            with transaction(self._factory) as session:
                known = habit_repo.find_by_name(session, name)
                if known is not None and known.active:
                    raise HabitError(f"{known.name} is already one of the habits.")
                if known is not None:  # picked up again, with its history
                    habit_repo.update_habit(session, known.id, at=now, is_active=True, frequency=frequency)
                    habit_id = known.id
                else:
                    habit_id = habit_repo.create_habit(
                        session, name=name, frequency=frequency, category=category, at=now
                    )
                row = habit_repo.get_habit(session, habit_id)
                assert row is not None  # written in this transaction
                return _views(session, [row], now.astimezone(zone(session)).date())[0]

        return await asyncio.to_thread(run)

    async def archive(self, habit_id: int, now: datetime) -> None:
        def run() -> None:
            with transaction(self._factory) as session:
                row = habit_repo.get_habit(session, habit_id, lock=True)
                if row is None or not row.active:
                    raise UnknownHabit
                habit_repo.update_habit(session, habit_id, at=now, is_active=False)

        await asyncio.to_thread(run)


def _streak(s: HabitStats) -> str:
    return f"streak {s.streak} {s.unit}{'' if s.streak == 1 else 's'}, best {s.best}"


def _line(h: Habit) -> str:
    s = h.stats
    state = f"{s.today} today" if s.today else "due today" if s.due else "not due today"
    return f"{h.name} ({h.frequency or ANYTIME}): {state}, {_streak(s)}, done {s.done_30} of the last 30 days"


def habit_tools(book: HabitBook) -> list[ToolSpec]:
    async def show(args: dict[str, Any], ctx: ToolContext) -> str:
        return "\n".join(_line(h) for h in await book.all(ctx.now)) or "No habits are being tracked yet."

    async def log(args: dict[str, Any], ctx: ToolContext) -> str:
        said = str(args["habit"]).strip().lower()
        habits = await book.all(ctx.now)
        matches = [h for h in habits if h.name.lower() == said] or [h for h in habits if said in h.name.lower()]
        if len(matches) != 1:
            names = ", ".join(h.name for h in matches or habits)
            raise HabitError(f"Which habit? {names}." if names else "No habits are being tracked yet.")
        status = str(args.get("status") or DONE)
        try:
            day = date.fromisoformat(str(args["day"])) if args.get("day") else None
        except ValueError as err:
            raise HabitError("That isn't a real date.") from err
        done = await book.log(matches[0].id, None if status == "clear" else status, ctx.now, day=day)
        return f"Saved. {_line(done)}"

    async def add(args: dict[str, Any], ctx: ToolContext) -> str:
        return f"Added. {_line(await book.add(str(args['name']), str(args['frequency']), ctx.now))}"

    return [
        ToolSpec(
            name="habits_list",
            outside=False,
            group=GROUP,
            description="Zach's habits: which are due or done today, streaks, and the last 30 days.",
            input_schema={"type": "object", "properties": {}},
            handler=show,
            activity="Looking at your habits",
        ),
        ToolSpec(
            name="habit_log",
            group=GROUP,
            description="Check off one of Zach's habits when he says he did it, skipped it or missed it.",
            input_schema={
                "type": "object",
                "properties": {
                    "habit": {"type": "string", "minLength": 1, "maxLength": 100, "description": "Its name."},
                    "status": {
                        "type": "string",
                        "enum": [DONE, SKIPPED, MISSED, "clear"],
                        "description": "Default done. skipped = a good reason not to; clear = undo.",
                    },
                    "day": {
                        "type": "string",
                        "pattern": r"^\d{4}-\d{2}-\d{2}$",
                        "description": "Default today; up to a week back.",
                    },
                },
                "required": ["habit"],
            },
            handler=log,
            writes=True,
            act_then_tell=True,
            activity="Checking that off",
        ),
        ToolSpec(
            name="habit_add",
            group=GROUP,
            description="Start tracking a new habit, when Zach asks for it.",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "minLength": 1, "maxLength": 100, "pattern": r"\S"},
                    "frequency": {"type": "string", "maxLength": 60, "description": f"One of: {FREQUENCIES}."},
                },
                "required": ["name", "frequency"],
            },
            handler=add,
            writes=True,
            act_then_tell=True,
            activity="Adding a habit",
        ),
    ]


def utc_now() -> datetime:
    return datetime.now(UTC)
