"""Memory jobs: the idle sweep every few minutes, consolidation nightly in the owner's timezone."""

from datetime import UTC, datetime
from typing import Any

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from thea_agent.scheduler.proactive import CONSOLIDATION_JOB, REMINDER_JOB, SWEEP_JOB, build_scheduler


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, datetime]] = []

    async def sweep(self, *, now: datetime) -> list[Any]:
        self.calls.append(("sweep", now))
        return []

    async def run(self, *, now: datetime) -> Any:
        self.calls.append(("consolidate", now))
        return None


async def test_jobs_are_registered_with_their_schedules() -> None:
    rec = Recorder()
    scheduler = build_scheduler(closer=rec, nightly=rec, timezone="America/New_York")
    sweep, nightly = scheduler.get_job(SWEEP_JOB), scheduler.get_job(CONSOLIDATION_JOB)
    assert isinstance(sweep.trigger, IntervalTrigger) and sweep.trigger.interval.total_seconds() == 300
    assert isinstance(nightly.trigger, CronTrigger)
    assert str(nightly.trigger.timezone) == "America/New_York"
    assert {f.name: str(f) for f in nightly.trigger.fields}["hour"] == "3"
    assert sweep.max_instances == 1 and sweep.coalesce


async def test_jobs_call_through_with_utc_now() -> None:
    rec = Recorder()
    scheduler = build_scheduler(closer=rec, nightly=rec, timezone=None)
    await scheduler.get_job(SWEEP_JOB).func()
    await scheduler.get_job(CONSOLIDATION_JOB).func()
    assert [name for name, _ in rec.calls] == ["sweep", "consolidate"]
    assert all(when.tzinfo is UTC for _, when in rec.calls)


async def test_reminders_are_checked_every_few_seconds() -> None:
    fired: list[datetime] = []

    class Reminders:
        async def fire(self, now: datetime) -> None:
            fired.append(now)

    scheduler = build_scheduler(closer=Recorder(), nightly=Recorder(), timezone=None, reminders=Reminders())
    job = scheduler.get_job(REMINDER_JOB)
    assert job.trigger.interval.total_seconds() <= 10
    await job.func()
    assert fired[0].tzinfo is UTC


async def test_a_failing_job_is_logged_not_raised() -> None:
    class Broken(Recorder):
        async def sweep(self, *, now: datetime) -> list[Any]:
            raise RuntimeError("db down")

    scheduler = build_scheduler(closer=Broken(), nightly=Recorder(), timezone=None)
    await scheduler.get_job(SWEEP_JOB).func()  # must not raise
