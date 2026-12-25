"""Helpers: work she hands off and reports on by herself (docs/agent-runtime.md#helpers)."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import pytest

from thea_agent.runtime.helpers import MOST_AT_ONCE, Helpers, Report, helper_tools
from thea_agent.tools.registry import ToolContext, ToolFailure

NOW = datetime(2026, 12, 25, 18, 0, tzinfo=UTC)


def ctx() -> ToolContext:
    return ToolContext(session_id=7, now=NOW, timezone="UTC", location=None)


def make(work: Callable[[str, int, bool], Awaitable[Report]]) -> tuple[Helpers, list[tuple[int, str]]]:
    told: list[tuple[int, str]] = []

    async def tell(session_id: int, report: Report) -> None:
        told.append((session_id, report.text))

    helpers = Helpers(tell)
    helpers.work = work
    return helpers, told


async def test_several_jobs_run_at_once_and_each_reports() -> None:
    together = asyncio.Barrier(2)

    async def work(task: str, session_id: int, careful: bool) -> Report:
        await together.wait()  # only passes if both are running
        return Report(f"{task} is finished.", outside=False)

    helpers, told = make(work)
    start, _ = helper_tools(helpers)
    answer = await start.handler({"tasks": ["a", "b"]}, ctx())
    assert "report" in answer
    await helpers.finished()
    assert sorted(told) == [(7, "a is finished."), (7, "b is finished.")]


async def test_the_screen_hears_who_is_still_at_it() -> None:
    go = asyncio.Event()

    async def work(task: str, session_id: int, careful: bool) -> Report:
        await go.wait()
        return Report("ok", outside=False)

    helpers, _ = make(work)
    seen: list[list[str]] = []
    helpers.on_change = lambda: seen.append([j.task for j in helpers.jobs if j.state == "running"])
    start, _ = helper_tools(helpers)
    await start.handler({"tasks": ["a", "b"]}, ctx())
    assert seen == [["a", "b"]]
    go.set()
    await helpers.finished()
    assert seen[-1] == []


async def test_what_she_read_makes_a_helper_careful_too() -> None:
    seen: list[bool] = []

    async def work(task: str, session_id: int, careful: bool) -> Report:
        seen.append(careful)
        return Report("ok", outside=False)

    helpers, _ = make(work)
    start, _ = helper_tools(helpers)
    context = ctx()
    await start.handler({"tasks": ["a"]}, context)
    context.read_outside.add("web_search")
    await start.handler({"tasks": ["b"]}, context)
    await helpers.finished()
    assert seen == [False, True]


async def test_a_helper_that_fails_says_so_and_too_many_are_refused() -> None:
    async def work(task: str, session_id: int, careful: bool) -> Report:
        await asyncio.sleep(0)
        raise RuntimeError("no")

    helpers, told = make(work)
    start, status = helper_tools(helpers)
    await start.handler({"tasks": [str(n) for n in range(MOST_AT_ONCE)]}, ctx())
    with pytest.raises(ToolFailure):
        await start.handler({"tasks": ["one more"]}, ctx())
    await helpers.finished()
    assert len(told) == MOST_AT_ONCE and "didn't" in told[0][1]
    assert "failed" in await status.handler({}, ctx())


async def test_stopping_ends_them_without_a_report() -> None:
    async def work(task: str, session_id: int, careful: bool) -> Report:
        await asyncio.sleep(30)
        return Report("never", outside=False)

    helpers, told = make(work)
    start, _ = helper_tools(helpers)
    await start.handler({"tasks": ["a"]}, ctx())
    await helpers.stop()
    assert told == [] and helpers.running == 0
