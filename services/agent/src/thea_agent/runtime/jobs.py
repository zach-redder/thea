"""Jobs: work that takes a while, done in the background while they get on with their day (ADR 0030).

Each is the same THEA with the same tools and its own thread of thought (`TurnRunner.work_alone`). It says what it
plans, ticks that off and notes what it finds, so the screen can show how far it is, and a restart goes on from
there. It asks for approval like any turn does. Its report goes into the conversation it came from, right away or
at the time that was asked for.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import config_repo, conversation_repo, mode_repo, prompts_repo

logger = logging.getLogger(__name__)

GROUP = "herself"
KEPT_AS = "job"
MOST_AT_ONCE = 4
MOST_STEPS = 8
MOST_NOTES = 20
MOST_TRIES = 4  # a job that takes the whole service down with it mustn't do so forever
LIMIT_S = 60 * 60.0
KEPT = 8


class Job(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:8])
    title: str
    task: str
    session_id: int
    careful: bool  # something other people wrote went into it
    state: Literal["running", "paused", "done", "failed"] = "running"
    steps: list[str] = []
    done: int = 0  # how many of the steps
    now: str = ""  # what it's doing this minute
    notes: list[str] = []
    report: str = ""
    outside: bool = False
    tell_at: datetime | None = None
    told: bool = False
    tries: int = 0
    started_at: datetime
    ended_at: datetime | None = None
    private: bool = Field(default=False, exclude=True)


@dataclass(frozen=True)
class Report:
    text: str  # empty: it was stopped, so there's nothing to tell
    outside: bool  # something other people wrote went into it


class Kept(Protocol):
    def load(self) -> dict[str, str]: ...
    def save(self, name: str, text: str, at: datetime) -> None: ...
    def remove(self, name: str) -> None: ...
    def is_private(self, session_id: int) -> bool: ...


class JobRows:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory

    def load(self) -> dict[str, str]:
        with transaction(self._factory) as session:
            return prompts_repo.kept(session, KEPT_AS)

    def save(self, name: str, text: str, at: datetime) -> None:
        with transaction(self._factory) as session:
            prompts_repo.put_kept(session, KEPT_AS, name, text, at=at)

    def remove(self, name: str) -> None:
        with transaction(self._factory) as session:
            prompts_repo.remove_kept(session, KEPT_AS, name)

    def is_private(self, session_id: int) -> bool:
        with transaction(self._factory) as session:
            config = config_repo.get_config(session)
            talk = conversation_repo.get_conversation(session, session_id)
            now_private = config is not None and (config.privacy_mode or config.mode == mode_repo.PRIVATE)
            return now_private or (talk is not None and talk.private)


class Jobs:
    def __init__(
        self,
        rows: Kept,
        tell: Callable[[int, Report], Awaitable[bool]],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """`tell` puts a report into a conversation and gets it to Zach. False: it couldn't, so try again later."""
        self._rows = rows
        self._tell = tell
        self._clock = clock
        self.work: Callable[[Job], Awaitable[Report]] | None = None  # set once there's a runner
        self.on_change: Callable[[], None] = lambda: None
        self.all: list[Job] = []  # oldest first
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._loaded = False
        self._closing = False
        self._loading = asyncio.Lock()
        self._telling = asyncio.Lock()
        self._saving = asyncio.Lock()

    @property
    def running(self) -> int:
        return len(self._tasks)

    async def load(self) -> None:
        """What was going on before the last restart."""
        async with self._loading:
            if self._loaded:
                return
            found = []
            for name, text in (await asyncio.to_thread(self._rows.load)).items():
                try:
                    found.append(Job.model_validate_json(text))
                except ValidationError:
                    logger.warning("couldn't read job %s", name)
            self.all = sorted([*found, *self.all], key=lambda j: j.started_at)
            self._loaded = True

    def find(self, job_id: str) -> Job:
        for job in self.all:
            if job.id == job_id:
                return job
        raise ToolFailure("There's no job like that.")

    async def start(self, jobs: list[Job]) -> None:
        await self.load()
        self._room_for(len(jobs))
        for job in jobs:
            job.private = await asyncio.to_thread(self._rows.is_private, job.session_id)
            self.all.append(job)
            await self._begin(job)
        await self._make_room()
        self.on_change()

    def _room_for(self, more: int) -> None:
        if self.running + more > MOST_AT_ONCE:
            raise ToolFailure(f"At most {MOST_AT_ONCE} jobs at once, and {self.running} are still going.")

    async def _begin(self, job: Job) -> None:
        job.state, job.ended_at, job.tries = "running", None, job.tries + 1
        task = asyncio.create_task(self._run(job))
        self._tasks[job.id] = task

        def over(done: asyncio.Task[None]) -> None:
            if self._tasks.get(job.id) is done:
                del self._tasks[job.id]

        task.add_done_callback(over)
        await self._save(job)

    async def _run(self, job: Job) -> None:
        try:
            assert self.work is not None
            async with asyncio.timeout(LIMIT_S):
                report = await self.work(job)
        except asyncio.CancelledError:
            if not self._closing:  # closing down leaves it running, for the next start to pick up
                job.state, job.now = "paused", ""
                self.on_change()
            await asyncio.shield(self._save(job))  # what it noted last may not have got there
            raise
        except Exception as err:  # type only: an error can carry what was being worked on
            logger.warning("a job failed (%s)", type(err).__name__)
            self._gave_up(job)
        else:
            if not report.text:
                job.state = "paused"
            else:
                job.state, job.report, job.outside = "done", report.text, report.outside or job.careful
                job.done = len(job.steps)
        job.now, job.ended_at = "", self._clock()
        await self._save(job)
        self.on_change()
        await self._report(job)

    def _gave_up(self, job: Job) -> None:
        job.state, job.outside = "failed", job.careful
        job.report = f"That didn't work out: {job.title}. Want me to try again?"

    async def _report(self, job: Job) -> None:
        async with self._telling:
            if job.told or not job.report or job.state not in ("done", "failed"):
                return
            if job.tell_at is not None and self._clock() < job.tell_at:
                return
            try:
                job.told = await self._tell(job.session_id, Report(job.report, job.outside))
            except Exception as err:
                logger.warning("couldn't pass on a job's report (%s)", type(err).__name__)
            if job.told:
                await self._save(job)
                self.on_change()

    async def fire(self, now: datetime) -> None:
        """Goes on with what a restart cut off, and tells what's due."""
        await self.load()
        for job in list(self.all):
            if job.state == "running" and job.id not in self._tasks and self.running < MOST_AT_ONCE:
                if job.tries >= MOST_TRIES:
                    self._gave_up(job)
                    job.ended_at = now
                    await self._save(job)
                else:
                    job.careful = job.careful or bool(job.notes)  # they may be other people's words
                    await self._begin(job)
                self.on_change()
            await self._report(job)

    async def progress(self, job: Job, steps: list[str] | None, done: int | None, found: str | None) -> None:
        if steps:
            job.steps = steps[:MOST_STEPS]
        if done is not None:
            job.done = done
        job.done = max(0, min(job.done, len(job.steps)))
        if found:
            job.notes = [*job.notes, found][-MOST_NOTES:]
        await self._save(job)
        self.on_change()

    def doing(self, job: Job, activity: str) -> None:
        if activity != job.now:
            job.now = activity
            self.on_change()

    async def pause(self, job: Job) -> None:
        task = self._tasks.get(job.id)
        if task is None:
            raise ToolFailure("That one isn't running.")
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def go_on(self, job: Job) -> None:
        if job.id in self._tasks or job.state == "done":
            raise ToolFailure("That one is finished." if job.state == "done" else "That one is still going.")
        self._room_for(1)
        job.report, job.told, job.tries = "", False, 0
        job.careful = job.careful or bool(job.notes)
        await self._begin(job)
        self.on_change()

    async def _save(self, job: Job) -> None:
        if job.private:
            return
        async with self._saving:  # in order, so an older state can't land on top of a newer one
            await asyncio.to_thread(self._rows.save, job.id, job.model_dump_json(), self._clock())

    async def _make_room(self) -> None:
        over = [j for j in self.all if j.id not in self._tasks and (j.told or j.state == "paused")]
        for job in over[: max(0, len(self.all) - KEPT)]:
            self.all.remove(job)
            await asyncio.to_thread(self._rows.remove, job.id)

    async def finished(self) -> None:
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    async def pause_all(self) -> None:
        for task in list(self._tasks.values()):
            task.cancel()
        await self.finished()

    async def close(self) -> None:
        self._closing = True
        await self.pause_all()


def so_far(job: Job) -> str:
    """For one that goes on after a break: what it had already."""
    if not job.steps and not job.notes:
        return ""
    steps = [f"[{'done' if n < job.done else 'to do'}] {step}" for n, step in enumerate(job.steps)]
    return "\n".join(
        [
            "You were interrupted. This is how far you got; check before you do anything twice.",
            *steps,
            *(f"Found: {n}" for n in job.notes),
        ]
    )


def _moment(text: str, ctx: ToolContext) -> datetime:
    try:
        at = datetime.fromisoformat(text)
    except ValueError as err:
        raise ToolFailure("tell_at is a time like 2026-12-25T20:00.") from err
    return (at if at.tzinfo else at.replace(tzinfo=ZoneInfo(ctx.timezone or "UTC"))).astimezone(UTC)


def _line(job: Job, ctx: ToolContext) -> str:
    parts = [f"{job.id} {job.state}: {job.title}"]
    if job.steps:
        parts.append(f"{job.done} of {len(job.steps)} steps")
    if job.state == "running" and job.now:
        parts.append(job.now)
    if job.tell_at and not job.told:
        parts.append(f"to be told at {job.tell_at.astimezone(ZoneInfo(ctx.timezone or 'UTC')):%H:%M}")
    lines = [", ".join(parts), *(f"  found: {note}" for note in job.notes[-5:])]
    return "\n".join([*lines, *([f"  report: {job.report}"] if job.report else [])])


def job_tools(jobs: Jobs) -> list[ToolSpec]:
    async def start(args: dict[str, Any], ctx: ToolContext) -> str:
        await jobs.start(
            [
                Job(
                    title=" ".join(j["title"].split()),
                    task=j["task"],
                    session_id=ctx.session_id,
                    careful=bool(ctx.read_outside),
                    tell_at=_moment(j["tell_at"], ctx) if j.get("tell_at") else None,
                    started_at=ctx.now,
                )
                for j in args["jobs"]
            ]
        )
        return "Started, and on the screen. Each one reports by itself when it's done, so just say you're on it."

    async def status(args: dict[str, Any], ctx: ToolContext) -> str:
        await jobs.load()
        return "\n".join(_line(j, ctx) for j in jobs.all) or "There are no jobs."

    async def stop(args: dict[str, Any], ctx: ToolContext) -> str:
        await jobs.pause(jobs.find(args["id"]))
        return "Stopped. It can go on later from where it was."

    async def go_on(args: dict[str, Any], ctx: ToolContext) -> str:
        await jobs.go_on(jobs.find(args["id"]))
        return "Going on with it."

    async def progress(args: dict[str, Any], ctx: ToolContext) -> str:
        if ctx.job is None:
            raise ToolFailure("Only for a job in the background.")
        await jobs.progress(jobs.find(ctx.job), args.get("steps"), args.get("done"), args.get("found"))
        return "Noted."

    one = {"type": "object", "properties": {"id": {"type": "string", "maxLength": 20}}, "required": ["id"]}
    return [
        ToolSpec(
            name="job_start",
            group=GROUP,
            description=(
                "Take on work that needs many steps or a while: research, comparing things, sorting files, building "
                "something, anything they say to look into and come back with. It runs in the background with your "
                "tools and shows its progress on the screen, so you keep talking, and it tells them how it went. It "
                "knows nothing but what you write: give the goal, every detail, and what done looks like. Give "
                "tell_at when they said when they want to hear it (tonight, tomorrow morning). Several only if "
                "they're independent, and the mouse and keyboard for one at most. For anything quick, do it yourself."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "jobs": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": MOST_AT_ONCE,
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {
                                    "type": "string",
                                    "minLength": 1,
                                    "maxLength": 60,
                                    "description": "What it is in a few words, for the screen",
                                },
                                "task": {"type": "string", "minLength": 1, "maxLength": 3000},
                                "tell_at": {"type": "string", "description": "Local time, like 2026-12-25T20:00"},
                            },
                            "required": ["title", "task"],
                            "additionalProperties": False,
                        },
                    }
                },
                "required": ["jobs"],
            },
            handler=start,
            outside=False,
            activity="Taking that on",
        ),
        ToolSpec(
            name="job_status",
            group=GROUP,
            description="The background jobs: how far each is, what it found, and its id.",
            input_schema={"type": "object", "properties": {}},
            handler=status,
            outside=True,  # what they found may be other people's words
            activity="Checking on the jobs",
        ),
        ToolSpec(
            name="job_stop",
            group=GROUP,
            description="Stop a background job. What it has so far is kept.",
            input_schema=one,
            handler=stop,
            outside=False,
            activity="Stopping that",
        ),
        ToolSpec(
            name="job_continue",
            group=GROUP,
            description="Go on with a job that was stopped or failed, from where it was.",
            input_schema=one,
            handler=go_on,
            outside=False,
            activity="Picking that up again",
        ),
        ToolSpec(
            name="job_progress",
            group=GROUP,
            description=(
                "Only while you work on a background job: the plan as short steps, how many are done, and anything "
                "worth keeping that you found."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": MOST_STEPS,
                        "items": {"type": "string", "minLength": 1, "maxLength": 60},
                    },
                    "done": {"type": "integer", "minimum": 0, "maximum": MOST_STEPS},
                    "found": {"type": "string", "maxLength": 400},
                },
            },
            handler=progress,
            outside=False,
            activity="Noting that down",
        ),
    ]
