"""What Zach has to do. One TaskBook serves the dashboard, THEA's tools and what's found in his accounts.

A daily task comes back on its next day, checked off or not; it keeps no history, a habit does that (docs/focus.md).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.stats.aggregators import parse_frequency
from thea_agent.stats.habits import zone
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import task_repo
from thea_db.repositories.task_repo import TaskRow

GROUP = "tasks"
MAX_OPEN = 300
MAX_TITLE = 200
REPEATS = "daily, weekdays, weekends, or days like mon, wed"
HIS, HERS = "zach", "thea"

State = Literal["open", "done", "removed"]
GOAL = {"title", "notes", "repeats", "minutes"}  # changing these could make it easier


class TaskError(ToolFailure):
    """Something about the request; the message is for Zach."""


class NotYet(TaskError):
    """It isn't done yet, as far as she can tell."""


class UnknownTask(TaskError):
    def __init__(self) -> None:
        super().__init__("There's no task like that.")


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    notes: str | None
    project: str | None
    due_on: date | None
    repeats: str | None
    important: bool
    minutes: int | None
    state: State
    pressing: bool  # for today: due, overdue, or one of its days
    late: bool
    source: str
    source_url: str | None


def _on_its_day(row: TaskRow, today: date) -> bool:
    days = parse_frequency(row.repeats).weekdays
    return days is not None and today.weekday() in days


def _task(row: TaskRow, today: date) -> Task:
    if row.closed_at is not None:
        state: State = "done" if row.done_on is not None else "removed"
    else:
        state = "done" if row.done_on == today else "open"
    return Task(
        id=row.id,
        title=row.title,
        notes=row.notes,
        project=row.project,
        due_on=row.due_on,
        repeats=row.repeats,
        important=row.important,
        minutes=row.minutes,
        state=state,
        pressing=_on_its_day(row, today) if row.repeats else row.due_on is not None and row.due_on <= today,
        late=row.due_on is not None and row.due_on < today,
        source=row.source,
        source_url=row.source_url,
    )


def _order(task: Task) -> tuple[bool, bool, bool, date]:
    """What presses most first; what was added first, among equals (sorting keeps that)."""
    return not task.late, not task.pressing, not task.important, task.due_on or date.max


def _title(text: str) -> str:
    title = " ".join(text.split())[:MAX_TITLE]
    if not title:
        raise TaskError("A task needs a name.")
    return title


def _days(repeats: str | None) -> str | None:
    said = " ".join((repeats or "").lower().split())
    if not said:
        return None
    if parse_frequency(said).weekdays is None:
        raise TaskError(f"The days it repeats on have to be one of: {REPEATS}.")
    return said


class TaskBook:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._factory = session_factory
        # Asked before a task is done, removed or made another one. It raises if a hardcore session says no.
        self.guard: Callable[[int, State | Literal["changed"], datetime, str | None], Awaitable[None]] | None = None

    async def _run[T](self, work: Callable[[Session, date], T], now: datetime) -> T:
        def run() -> T:
            with transaction(self._factory) as session:
                return work(session, now.astimezone(zone(session)).date())

        return await asyncio.to_thread(run)

    async def today(self, now: datetime) -> date:
        return await self._run(lambda _, today: today, now)

    async def open(self, now: datetime) -> list[Task]:
        """What there is to do, the most pressing first. Daily ones only on their days."""

        def read(session: Session, today: date) -> list[Task]:
            tasks = [_task(r, today) for r in task_repo.not_closed(session)]
            return sorted((t for t in tasks if t.state == "open" and (t.pressing or not t.repeats)), key=_order)

        return await self._run(read, now)

    async def resting(self, now: datetime) -> list[Task]:
        """Daily ones that aren't for today."""

        def read(session: Session, today: date) -> list[Task]:
            tasks = [_task(r, today) for r in task_repo.not_closed(session)]
            return [t for t in tasks if t.repeats and t.state == "open" and not t.pressing]

        return await self._run(read, now)

    async def done_today(self, now: datetime) -> list[Task]:
        return await self._run(lambda s, today: [_task(r, today) for r in task_repo.done_on(s, today)], now)

    async def add(
        self,
        title: str,
        now: datetime,
        *,
        due_on: date | None = None,
        repeats: str | None = None,
        notes: str | None = None,
        project: str | None = None,
        important: bool = False,
        minutes: int | None = None,
        source: str = HIS,
    ) -> Task:
        title, repeats = _title(title), _days(repeats)
        _one_or_the_other(repeats, due_on)

        def write(session: Session, today: date) -> Task:
            if task_repo.count_open(session) >= MAX_OPEN:
                raise TaskError(f"There are already {MAX_OPEN} open tasks. Clear some first.")
            if _same(session, title):
                raise TaskError(f"{title} is already on the list.")
            row = task_repo.add(
                session,
                at=now,
                title=title,
                due_on=due_on,
                repeats=repeats,
                notes=notes,
                project=project,
                important=important,
                minutes=minutes,
                source=source,
            )
            return _task(row, today)

        return await self._run(write, now)

    async def bring_in(
        self,
        title: str,
        now: datetime,
        *,
        source: str,
        source_id: str,
        source_url: str | None = None,
        due_on: date | None = None,
        project: str | None = None,
    ) -> Task | None:
        """One found in an account. None if it's here already, or was: done and removed ones don't come back."""
        title = _title(title)

        def write(session: Session, today: date) -> Task | None:
            if task_repo.known(session, source, source_id) or _same(session, title):
                return None
            if task_repo.count_open(session) >= MAX_OPEN:
                return None
            row = task_repo.add(
                session,
                at=now,
                title=title,
                due_on=due_on,
                project=project,
                important=False,
                source=source,
                source_id=source_id,
                source_url=source_url,
            )
            return _task(row, today)

        return await self._run(write, now)

    async def finish(self, source: str, source_ids: Collection[str], now: datetime) -> None:
        """Those were finished where they came from."""

        def write(session: Session, today: date) -> None:
            for source_id, task_id in task_repo.open_from(session, source).items():
                if source_id in source_ids:
                    task_repo.change(session, task_id, at=now, done_on=today, closed_at=now)

        if source_ids:
            await self._run(write, now)

    async def titles(self, source: str) -> list[str]:
        """What was found there so far, done or not."""

        def read() -> list[str]:
            with transaction(self._factory) as session:
                return task_repo.titles_from(session, source, limit=60)

        return await asyncio.to_thread(read)

    async def change(self, task_id: int, now: datetime, **values: Any) -> Task:
        """Only what's given: title, notes, project, due_on, repeats, important, minutes."""
        if "title" in values:
            values["title"] = _title(str(values["title"] or ""))
        if "repeats" in values:
            values["repeats"] = _days(values["repeats"])
        if self.guard is not None and await self._run(lambda s, _: _other_goal(task_repo.get(s, task_id), values), now):
            await self.guard(task_id, "changed", now, None)

        def write(session: Session, today: date) -> Task:
            row = task_repo.get(session, task_id, lock=True)
            if row is None or row.closed_at is not None:
                raise UnknownTask
            _one_or_the_other(values.get("repeats", row.repeats), values.get("due_on", row.due_on))
            return _task(task_repo.change(session, task_id, at=now, **values), today)

        return await self._run(write, now)

    async def settle(self, task_id: int, state: State, now: datetime, *, said: str | None = None) -> Task:
        """`said`: what he says he did for it, if he did."""
        if self.guard is not None and state != "open":
            await self.guard(task_id, state, now, said)

        def write(session: Session, today: date) -> Task:
            row = task_repo.get(session, task_id, lock=True)
            if row is None:
                raise UnknownTask
            closed = state == "removed" or (state == "done" and not row.repeats)
            values = {"done_on": today if state == "done" else None, "closed_at": now if closed else None}
            return _task(task_repo.change(session, task_id, at=now, **values), today)

        return await self._run(write, now)


def _other_goal(row: TaskRow | None, values: dict[str, Any]) -> bool:
    return row is not None and any(k in values and values[k] != getattr(row, k) for k in GOAL)


def _one_or_the_other(repeats: str | None, due_on: date | None) -> None:
    if repeats and due_on is not None:
        raise TaskError("A task either repeats or has a day it's due, not both.")


def _same(session: Session, title: str) -> bool:
    return any(r.title.casefold() == title.casefold() for r in task_repo.not_closed(session))


def due_words(task: Task, today: date) -> str:
    if task.repeats:
        return f"repeats {task.repeats}"
    if task.due_on is None:
        return ""
    days = (task.due_on - today).days
    if days < 0:
        return f"overdue by {-days} day{'' if days == -1 else 's'}"
    named = {0: "due today", 1: "due tomorrow"}
    return named.get(days, f"due {task.due_on:%a} {task.due_on.day} {task.due_on:%b}")


def line(task: Task, today: date) -> str:
    more = [
        due_words(task, today),
        "important" if task.important else "",
        f"about {task.minutes} min" if task.minutes else "",
        f"for {task.project}" if task.project else "",
        f"from {task.source}" if task.source not in (HIS, HERS) else "",
    ]
    about = ", ".join(m for m in more if m)
    return f"#{task.id} {task.title}" + (f" ({about})" if about else "") + (f": {task.notes}" if task.notes else "")


def _day(said: object) -> date | None:
    if said is None or said == "none":
        return None
    try:
        return date.fromisoformat(str(said))
    except ValueError as err:
        raise TaskError("That isn't a real date.") from err


def pick(said: str, tasks: list[Task]) -> Task:
    """The one meant by words from it, or by its number."""
    said = said.strip().casefold()
    found = (
        [t for t in tasks if said in (f"#{t.id}", str(t.id))]
        or [t for t in tasks if said == t.title.casefold()]
        or [t for t in tasks if said in t.title.casefold()]
    )
    if len(found) != 1:
        choices = "; ".join(f"#{t.id} {t.title}" for t in (found or tasks)[:12])
        raise TaskError(f"Which one: {choices}?" if choices else "The list is empty.")
    return found[0]


def pick_marked(ctx: ToolContext, said: str, tasks: list[Task], tool: str) -> Task:
    """`pick`, for a tool: what it answers has the task's title in it, or everybody's if it can't tell which."""
    try:
        task = pick(said, tasks)
    except TaskError:
        mark_outside(ctx, tasks, tool)
        raise
    mark_outside(ctx, [task], tool)
    return task


def from_outside(task: Task) -> bool:
    return task.source not in (HIS, HERS)


def mark_outside(ctx: ToolContext, tasks: Iterable[Task], tool: str) -> None:
    """A title from an account is other people's words, so what she does after reading it is watched more closely."""
    if any(from_outside(t) for t in tasks):
        ctx.read_outside.add(tool)


def task_tools(book: TaskBook) -> list[ToolSpec]:
    def today(ctx: ToolContext) -> date:
        return ctx.now.astimezone(ZoneInfo(ctx.timezone or "UTC")).date()

    async def show(args: dict[str, Any], ctx: ToolContext) -> str:
        open_, resting, done = await asyncio.gather(book.open(ctx.now), book.resting(ctx.now), book.done_today(ctx.now))
        mark_outside(ctx, [*open_, *resting, *done], "tasks_list")
        lines = [line(t, today(ctx)) for t in open_] or ["Nothing left to do."]
        if resting:
            lines.append("Not today: " + "; ".join(f"#{t.id} {t.title} ({t.repeats})" for t in resting))
        if done:
            lines.append("Done today: " + "; ".join(t.title for t in done))
        return "\n".join(lines)

    async def add(args: dict[str, Any], ctx: ToolContext) -> str:
        # His list is about the day: what he puts on it is for today unless he says otherwise.
        said = "due" in args or args.get("repeats")
        task = await book.add(
            str(args["title"]),
            ctx.now,
            due_on=_day(args.get("due")) if said else today(ctx),
            repeats=args.get("repeats"),
            notes=args.get("notes"),
            project=args.get("project"),
            important=bool(args.get("important")),
            minutes=args.get("minutes"),
        )
        return f"Added. {line(task, today(ctx))}"

    async def update(args: dict[str, Any], ctx: ToolContext) -> str:
        do = args.get("do")
        open_, resting, done = await asyncio.gather(book.open(ctx.now), book.resting(ctx.now), book.done_today(ctx.now))
        task = pick_marked(ctx, str(args["task"]), done if do == "reopen" else [*open_, *resting], "task_update")
        values: dict[str, Any] = {
            k: args[k] for k in ("title", "notes", "project", "important", "minutes") if k in args
        }
        if "due" in args:
            values["due_on"] = _day(args["due"])
        if "repeats" in args:
            values["repeats"] = None if args["repeats"] == "none" else args["repeats"]
        if do is None and not values:
            raise TaskError("Say what should change about it.")
        if do == "reopen":
            task = await book.settle(task.id, "open", ctx.now)
        if values:
            task = await book.change(task.id, ctx.now, **values)
        if do in ("done", "remove"):
            try:
                task = await book.settle(task.id, "done" if do == "done" else "removed", ctx.now, said=args.get("how"))
            except NotYet:
                ctx.read_outside.add("task_update")  # the reason may quote a page
                raise
        said = {"done": "Checked off.", "remove": "Removed.", "reopen": "Back on the list."}.get(str(do), "Changed.")
        return f"{said} {line(task, today(ctx))}"

    text = {"type": "string", "minLength": 1, "pattern": r"\S"}
    due = {"type": "string", "pattern": r"^(\d{4}-\d{2}-\d{2}|none)$"}
    details: dict[str, Any] = {
        "notes": {**text, "maxLength": 1000},
        "project": {**text, "maxLength": 100, "description": "The project it belongs to, by name."},
        "important": {"type": "boolean", "description": "Only if he says it matters more than the rest."},
        "minutes": {"type": "integer", "minimum": 1, "maximum": 1440, "description": "How long it takes, if known."},
    }
    return [
        ToolSpec(
            name="tasks_list",
            group=GROUP,
            outside=False,  # his own list; what's found in accounts isn't on it yet
            description="Zach's tasks, the most pressing first, with their numbers, and what got done today.",
            input_schema={"type": "object", "properties": {}},
            handler=show,
            activity="Looking at your tasks",
        ),
        ToolSpec(
            name="task_add",
            group=GROUP,
            description=(
                "Put something on Zach's task list. It's for today unless he says another day, or that it can wait. "
                "One call for each. "
                "To be told at a set time there's reminder_set; to keep a streak, habit_add."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "title": {**text, "maxLength": MAX_TITLE, "description": "Short: 'Write the intro'."},
                    "due": {**due, "description": "His local date, YYYY-MM-DD; none: some day. Left out: today."},
                    "repeats": {**text, "maxLength": 60, "description": f"For a daily task: {REPEATS}."},
                    **details,
                },
                "required": ["title"],
            },
            handler=add,
            writes=True,
            act_then_tell=True,
            activity="Adding a task",
        ),
        ToolSpec(
            name="task_update",
            timeout_s=45,  # in a hardcore session the work is looked at first
            group=GROUP,
            description="Check off, reopen, remove or change one of Zach's tasks.",
            input_schema={
                "type": "object",
                "properties": {
                    "task": {**text, "maxLength": MAX_TITLE, "description": "Words from it, or its number like #4."},
                    "do": {"type": "string", "enum": ["done", "reopen", "remove"], "description": "Not for a change."},
                    "how": {
                        **text,
                        "maxLength": 600,
                        "description": "With done: what he says he did for it, in his own words, if any. Never yours.",
                    },
                    "title": {**text, "maxLength": MAX_TITLE},
                    "due": {**due, "description": "YYYY-MM-DD, or none."},
                    "repeats": {**text, "maxLength": 60, "description": f"{REPEATS}, or none."},
                    **details,
                },
                "required": ["task"],
            },
            handler=update,
            writes=True,
            act_then_tell=True,
            activity="Updating your tasks",
        ),
    ]
