"""Jobs: work she takes on in the background and comes back with (docs/agent-runtime.md#jobs)."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.runtime.jobs import MOST_AT_ONCE, MOST_TRIES, Job, JobRows, Jobs, Report, job_tools
from thea_agent.tools.registry import ToolContext, ToolFailure

NOW = datetime(2026, 12, 25, 18, 0, tzinfo=UTC)
Work = Callable[[Job], Awaitable[Report]]


class Rows:
    def __init__(self) -> None:
        self.rows: dict[str, str] = {}
        self.private = False

    def load(self) -> dict[str, str]:
        return dict(self.rows)

    def save(self, name: str, text: str, at: datetime) -> None:
        self.rows[name] = text

    def remove(self, name: str) -> None:
        self.rows.pop(name, None)

    def is_private(self, session_id: int) -> bool:
        return self.private


class Desk:
    """The jobs with everything around them pretended."""

    def __init__(self, work: Work, rows: Rows | None = None) -> None:
        self.now = NOW
        self.rows = rows or Rows()
        self.told: list[tuple[int, str]] = []
        self.reachable = True
        self.jobs = Jobs(self.rows, self._tell, clock=lambda: self.now)
        self.jobs.work = work
        self.tools = {t.name: t for t in job_tools(self.jobs)}

    async def _tell(self, session_id: int, report: Report) -> bool:
        if self.reachable:
            self.told.append((session_id, report.text))
        return self.reachable

    async def use(self, name: str, args: dict[str, Any] | None = None, **more: Any) -> str:
        context = ToolContext(session_id=7, now=self.now, timezone="America/Detroit", location=None, **more)
        return await self.tools[f"job_{name}"].handler(args or {}, context)

    async def start(self, *titles: str, **more: Any) -> str:
        return await self.use("start", {"jobs": [{"title": t, "task": f"do {t}", **more} for t in titles]})


async def quickly(job: Job) -> Report:
    return Report(f"{job.title} is finished.", outside=False)


async def forever(job: Job) -> Report:
    await asyncio.sleep(30)
    raise AssertionError


async def test_several_run_at_once_and_each_reports() -> None:
    together = asyncio.Barrier(2)

    async def work(job: Job) -> Report:
        await together.wait()  # only passes if both are running
        return await quickly(job)

    desk = Desk(work)
    await desk.start("a", "b")
    await desk.jobs.finished()
    assert sorted(desk.told) == [(7, "a is finished."), (7, "b is finished.")]


async def test_it_says_what_it_plans_how_far_it_is_and_what_it_found() -> None:
    desk = Desk(quickly)

    async def work(job: Job) -> Report:
        await desk.use("progress", {"steps": ["Search", "Compare", "Write"]}, job=job.id)
        await desk.use("progress", {"done": 2, "found": "The first is cheaper."}, job=job.id)
        assert "2 of 3" in await desk.use("status")
        return await quickly(job)

    desk.jobs.work = work
    seen: list[tuple[int, int]] = []
    desk.jobs.on_change = lambda: seen.append((desk.jobs.all[0].done, len(desk.jobs.all[0].steps)))
    await desk.start("a")
    await desk.jobs.finished()
    assert (0, 3) in seen and (2, 3) in seen
    job = desk.jobs.all[0]
    assert (job.state, job.done, job.notes) == ("done", 3, ["The first is cheaper."])


async def test_only_a_job_can_report_progress() -> None:
    with pytest.raises(ToolFailure):
        await Desk(quickly).use("progress", {"done": 1})


async def test_told_at_the_time_that_was_asked_for() -> None:
    desk = Desk(quickly)
    await desk.start("a", tell_at="2026-12-25T20:00")  # his evening: 01:00 UTC
    await desk.jobs.finished()
    assert desk.told == []
    desk.now = datetime(2026, 12, 26, 0, 59, tzinfo=UTC)
    await desk.jobs.fire(desk.now)
    assert desk.told == []
    desk.now += timedelta(minutes=2)
    await desk.jobs.fire(desk.now)
    await desk.jobs.fire(desk.now)
    assert desk.told == [(7, "a is finished.")]


async def test_a_report_nobody_could_get_is_kept_for_later() -> None:
    desk = Desk(quickly)
    desk.reachable = False  # she was switched off meanwhile
    await desk.start("a")
    await desk.jobs.finished()
    desk.reachable = True
    await desk.jobs.fire(NOW)
    assert desk.told == [(7, "a is finished.")]


async def test_after_a_restart_it_goes_on_where_it_was() -> None:
    desk, noted = Desk(quickly), asyncio.Event()
    desk.jobs.on_change = lambda: noted.set() if desk.jobs.all[0].notes else None

    async def work(job: Job) -> Report:
        await desk.use("progress", {"steps": ["x", "y"], "done": 1, "found": "half"}, job=job.id)
        return await forever(job)

    desk.jobs.work = work
    await desk.start("a")
    await noted.wait()
    await desk.jobs.close()

    resumed: list[tuple[int, list[str], bool]] = []

    async def go_on(job: Job) -> Report:
        resumed.append((job.done, job.notes, job.careful))
        return await quickly(job)

    after = Desk(go_on, desk.rows)
    await after.jobs.fire(NOW)
    await after.jobs.finished()
    assert resumed == [(1, ["half"], True)]  # what it noted may be other people's words
    assert after.told == [(7, "a is finished.")]


async def test_one_that_never_gets_through_is_given_up() -> None:
    rows = Rows()
    for _ in range(MOST_TRIES):
        desk = Desk(forever, rows)
        if not rows.rows:
            await desk.start("a")
        await desk.jobs.fire(NOW)
        await asyncio.sleep(0)
        await desk.jobs.close()
    last = Desk(forever, rows)
    await last.jobs.fire(NOW)
    assert last.jobs.running == 0 and "didn't work out" in last.told[0][1]


async def test_stop_pauses_and_it_can_go_on() -> None:
    desk = Desk(forever)
    await desk.start("a")
    job = desk.jobs.all[0]
    await asyncio.sleep(0)
    await desk.use("stop", {"id": job.id})
    assert (job.state, desk.told, desk.jobs.running) == ("paused", [], 0)
    await desk.jobs.fire(NOW)
    assert desk.jobs.running == 0  # only when he says so
    desk.jobs.work = quickly
    await desk.use("continue", {"id": job.id})
    await desk.jobs.finished()
    assert desk.told == [(7, "a is finished.")]


async def test_stopped_from_outside_is_a_pause_too() -> None:
    async def work(job: Job) -> Report:
        return Report("", outside=False)  # "stop" ended its turn

    desk = Desk(work)
    await desk.start("a")
    await desk.jobs.finished()
    assert (desk.jobs.all[0].state, desk.told) == ("paused", [])


async def test_what_she_read_makes_a_job_careful() -> None:
    seen: list[bool] = []

    async def work(job: Job) -> Report:
        seen.append(job.careful)
        return await quickly(job)

    desk = Desk(work)
    await desk.start("a")
    await desk.use("start", {"jobs": [{"title": "b", "task": "b"}]}, read_outside={"web_search"})
    await desk.jobs.finished()
    assert seen == [False, True]


async def test_one_that_fails_says_so_and_too_many_are_refused() -> None:
    go = asyncio.Event()

    async def work(job: Job) -> Report:
        await go.wait()
        raise RuntimeError("no")

    desk = Desk(work)
    await desk.start(*(str(n) for n in range(MOST_AT_ONCE)))
    with pytest.raises(ToolFailure):
        await desk.start("one more")
    go.set()
    await desk.jobs.finished()
    assert len(desk.told) == MOST_AT_ONCE and "didn't" in desk.told[0][1]
    assert "failed" in await desk.use("status")


async def test_nothing_from_a_private_conversation_is_kept() -> None:
    rows = Rows()
    rows.private = True
    desk = Desk(quickly, rows)
    await desk.start("a")
    await desk.jobs.finished()
    assert rows.rows == {} and len(desk.told) == 1


async def test_old_ones_make_room() -> None:
    desk = Desk(quickly)
    for n in range(12):
        await desk.start(str(n))
        await desk.jobs.finished()
    assert len(desk.jobs.all) == len(desk.rows.rows) == 8
    assert desk.jobs.all[-1].title == "11"


def test_rows_survive_in_the_database(db_session_factory: sessionmaker[Session]) -> None:
    rows = JobRows(db_session_factory)
    rows.save("x", "{}", NOW)
    assert rows.load()["x"] == "{}"
    rows.remove("x")
    assert "x" not in rows.load()
