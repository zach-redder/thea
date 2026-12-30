"""APScheduler for background work. Phase 2: memory jobs (docs/memory.md#how-its-built-phase-2).

- every 5 minutes: close conversations idle past the continuity window (extract their memories)
- 03:30 in the owner's timezone: daily synthesis (consolidate memories, then refresh the narrative)
- every 5 seconds: reminders and timers that came due (scheduler/reminders.py), and the focus session (focus/session.py)
- every minute: is it time for the morning brief? (scheduler/brief.py)
- every minute: anything worth a nudge? (scheduler/nudges.py)
- every minute: a moment to speak up? (runtime/moments.py)
- every minute: anything to get ready? (runtime/preparing.py, runtime/mail_drafts.py)
- every 20 seconds: ends a transcript nobody stopped (memory/transcripts.py)
- every 15 minutes: integration syncs (GitHub, ...) refresh what she knows without being asked

Nudges she thinks of herself respect do_not_disturb. Reminders and the brief don't:
Zach asked for them at that time.
Started only by the real app lifespan, never in tests.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

logger = logging.getLogger(__name__)

SWEEP_JOB = "memory-sweep"
CONSOLIDATION_JOB = "daily-synthesis"
SWEEP_EVERY_MINUTES = 5
CONSOLIDATION_HOUR, CONSOLIDATION_MINUTE = 3, 30
SYNC_JOB = "sync"
SYNC_EVERY_MINUTES = 15
TRANSCRIPT_JOB = "transcript"
TRANSCRIPT_EVERY_SECONDS = 20
BRIEF_JOB = "morning-brief"
BRIEF_EVERY_SECONDS = 60
FOCUS_JOB = "focus"
FOCUS_EVERY_SECONDS = 5
NUDGE_JOB = "nudges"
NUDGE_EVERY_SECONDS = 60
MOMENT_JOB = "moments"
MOMENT_EVERY_SECONDS = 60
JOBS_JOB = "background_jobs"
JOBS_EVERY_SECONDS = 20
PREPARE_JOB = "prepare"
PREPARE_EVERY_SECONDS = 60
REMINDER_JOB = "reminders"
REMINDER_EVERY_SECONDS = 5


class Sweeper(Protocol):
    async def sweep(self, *, now: datetime) -> list[Any]: ...


class Nightly(Protocol):
    async def run(self, *, now: datetime) -> Any: ...


class Sync(Protocol):
    async def run(self, now: datetime) -> None: ...


class Reminders(Protocol):
    async def fire(self, now: datetime) -> None: ...


async def _always() -> bool:
    return True


def _guarded(
    name: str, work: Callable[[], Awaitable[Any]], on: Callable[[], Awaitable[bool]]
) -> Callable[[], Awaitable[None]]:
    async def job() -> None:
        try:
            if await on():
                await work()
        except Exception as err:  # a failed run waits for the next one; type only, errors can carry text
            logger.warning("%s failed (%s)", name, type(err).__name__)

    return job


class Recording(Protocol):
    async def check(self, now: datetime) -> None: ...


def _firing(work: Reminders) -> Callable[[], Awaitable[None]]:
    return lambda: work.fire(datetime.now(UTC))


def _runner(sync: Sync) -> Callable[[], Awaitable[None]]:
    return lambda: sync.run(datetime.now(UTC))


def build_scheduler(
    *,
    closer: Sweeper,
    nightly: Nightly,
    timezone: str | None,
    syncs: Sequence[Sync] = (),
    reminders: Reminders | None = None,
    brief: Reminders | None = None,
    nudges: Reminders | None = None,
    focus: Reminders | None = None,
    moments: Reminders | None = None,
    preparing: Sequence[Reminders] = (),
    jobs: Reminders | None = None,
    recording: Recording | None = None,
    on: Callable[[], Awaitable[bool]] = _always,
) -> AsyncIOScheduler:
    """`on`: false while she's switched off, and then nothing runs. What came due waits."""
    # The PC sleeps: what came due meanwhile runs once when it wakes, instead of being skipped as too late.
    scheduler = AsyncIOScheduler(timezone=UTC, job_defaults={"coalesce": True, "misfire_grace_time": 3600})
    scheduler.add_job(
        _guarded(SWEEP_JOB, lambda: closer.sweep(now=datetime.now(UTC)), on),
        IntervalTrigger(minutes=SWEEP_EVERY_MINUTES, timezone=UTC),
        id=SWEEP_JOB,
        name=SWEEP_JOB,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _guarded(CONSOLIDATION_JOB, lambda: nightly.run(now=datetime.now(UTC)), on),
        CronTrigger(hour=CONSOLIDATION_HOUR, minute=CONSOLIDATION_MINUTE, timezone=timezone or UTC),
        id=CONSOLIDATION_JOB,
        name=CONSOLIDATION_JOB,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,  # a laptop asleep at 03:30 still consolidates when it wakes
    )
    if reminders is not None:
        scheduler.add_job(
            _guarded(REMINDER_JOB, lambda: reminders.fire(datetime.now(UTC)), on),
            IntervalTrigger(seconds=REMINDER_EVERY_SECONDS, timezone=UTC),
            id=REMINDER_JOB,
            name=REMINDER_JOB,
            max_instances=1,
            coalesce=True,
        )
    if brief is not None:
        scheduler.add_job(
            _guarded(BRIEF_JOB, lambda: brief.fire(datetime.now(UTC)), on),
            IntervalTrigger(seconds=BRIEF_EVERY_SECONDS, timezone=UTC),
            id=BRIEF_JOB,
            name=BRIEF_JOB,
            max_instances=1,
            coalesce=True,
        )
    if focus is not None:
        scheduler.add_job(
            _guarded(FOCUS_JOB, lambda: focus.fire(datetime.now(UTC)), on),
            IntervalTrigger(seconds=FOCUS_EVERY_SECONDS, timezone=UTC),
            id=FOCUS_JOB,
            name=FOCUS_JOB,
            max_instances=1,
            coalesce=True,
        )
    if nudges is not None:
        scheduler.add_job(
            _guarded(NUDGE_JOB, lambda: nudges.fire(datetime.now(UTC)), on),
            IntervalTrigger(seconds=NUDGE_EVERY_SECONDS, timezone=UTC),
            id=NUDGE_JOB,
            name=NUDGE_JOB,
            max_instances=1,
            coalesce=True,
        )
    if moments is not None:
        scheduler.add_job(
            _guarded(MOMENT_JOB, lambda: moments.fire(datetime.now(UTC)), on),
            IntervalTrigger(seconds=MOMENT_EVERY_SECONDS, timezone=UTC),
            id=MOMENT_JOB,
            name=MOMENT_JOB,
            max_instances=1,
            coalesce=True,
        )
    if jobs is not None:
        scheduler.add_job(
            _guarded(JOBS_JOB, _firing(jobs), on),
            IntervalTrigger(seconds=JOBS_EVERY_SECONDS, timezone=UTC),
            id=JOBS_JOB,
            name=JOBS_JOB,
            max_instances=1,
            coalesce=True,
        )
    for i, work in enumerate(preparing):
        job = f"{PREPARE_JOB}-{i}"
        scheduler.add_job(
            _guarded(job, _firing(work), on),
            IntervalTrigger(seconds=PREPARE_EVERY_SECONDS, timezone=UTC),
            id=job,
            name=job,
            max_instances=1,
            coalesce=True,
        )
    if recording is not None:
        scheduler.add_job(  # even while she's off: switching off is one of the things that ends a transcript
            _guarded(TRANSCRIPT_JOB, lambda: recording.check(datetime.now(UTC)), _always),
            IntervalTrigger(seconds=TRANSCRIPT_EVERY_SECONDS, timezone=UTC),
            id=TRANSCRIPT_JOB,
            name=TRANSCRIPT_JOB,
            max_instances=1,
            coalesce=True,
        )
    for i, sync in enumerate(syncs):
        job = f"{SYNC_JOB}-{type(sync).__name__.lower()}-{i}"
        scheduler.add_job(
            _guarded(job, _runner(sync), on),
            IntervalTrigger(minutes=SYNC_EVERY_MINUTES, timezone=UTC),
            id=job,
            name=job,
            max_instances=1,
            coalesce=True,
            next_run_time=datetime.now(UTC),  # know the state at startup, not 15 minutes later
        )
    return scheduler
