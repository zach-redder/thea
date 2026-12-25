"""Work she hands off, so a long job doesn't hold up the conversation (docs/agent-runtime.md#helpers).

Each helper is the same THEA with the same tools and its own thread of thought (`TurnRunner.work_alone`).
Several run at once. They ask for approval like any turn does, "stop" ends them, and each one's report goes
into the conversation it came from.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

logger = logging.getLogger(__name__)

GROUP = "herself"
MOST_AT_ONCE = 4
LIMIT_S = 15 * 60.0
KEPT = 8


@dataclass
class Job:
    task: str
    state: str = "running"  # running | done | failed | stopped


@dataclass(frozen=True)
class Report:
    text: str  # empty: Zach stopped it, so there's nothing to tell
    outside: bool  # something other people wrote went into it


class Helpers:
    def __init__(self, tell: Callable[[int, Report], Awaitable[None]]) -> None:
        """`tell` puts a report into a conversation and gets it to Zach."""
        self._tell = tell
        self.work: Callable[[str, int, bool], Awaitable[Report]] | None = None  # set once there's a runner
        self.on_change: Callable[[], None] = lambda: None  # one started or ended
        self.jobs: deque[Job] = deque(maxlen=KEPT)
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def running(self) -> int:
        return len(self._tasks)

    def start(self, tasks: list[str], session_id: int, *, careful: bool) -> None:
        if self.running + len(tasks) > MOST_AT_ONCE:
            raise ToolFailure(f"At most {MOST_AT_ONCE} helpers at once, and {self.running} are still busy.")
        for task in tasks:
            job = Job(task)
            self.jobs.append(job)
            running = asyncio.create_task(self._run(job, session_id, careful))
            self._tasks.add(running)
            running.add_done_callback(self._tasks.discard)
        self.on_change()

    async def _run(self, job: Job, session_id: int, careful: bool) -> None:
        try:
            assert self.work is not None
            async with asyncio.timeout(LIMIT_S):
                report = await self.work(job.task, session_id, careful)
            job.state = "done" if report.text else "stopped"
        except asyncio.CancelledError:
            job.state = "stopped"
            raise
        except Exception as err:  # type only: an error can carry what was being worked on
            logger.warning("a helper failed (%s)", type(err).__name__)
            job.state = "failed"
            report = Report(f"That didn't work out: {job.task[:120]}. Want me to try again?", outside=careful)
        finally:
            self.on_change()
        try:
            if report.text:
                await self._tell(session_id, report)
        except Exception as err:
            logger.warning("couldn't pass on a helper's report (%s)", type(err).__name__)

    async def finished(self) -> None:
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await self.finished()


def helper_tools(helpers: Helpers) -> list[ToolSpec]:
    async def start(args: dict[str, Any], ctx: ToolContext) -> str:
        helpers.start(args["tasks"], ctx.session_id, careful=bool(ctx.read_outside))
        return "Started. Each one reports to him by itself when it's done, so just say you're on it."

    async def status(args: dict[str, Any], ctx: ToolContext) -> str:
        return "\n".join(f"- {j.state}: {j.task}" for j in helpers.jobs) or "Nothing was handed off."

    return [
        ToolSpec(
            name="helpers_start",
            group=GROUP,
            description=(
                "Hand off jobs that take many steps or a while (research, comparing things, sorting files, building "
                "something) to helpers with your tools. They work in the background at the same time, so you can keep "
                "talking, and each tells him how it went. They know nothing but what you write: give the goal, every "
                "detail they need, and what done looks like. Split only what's independent, and give the mouse and "
                "keyboard to one at most. For anything quick, do it yourself."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "tasks": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": MOST_AT_ONCE,
                        "items": {"type": "string", "minLength": 1, "maxLength": 3000},
                    }
                },
                "required": ["tasks"],
            },
            handler=start,
            outside=False,
            activity="Handing that off",
        ),
        ToolSpec(
            name="helpers_status",
            group=GROUP,
            description="How the jobs you handed off are going.",
            input_schema={"type": "object", "properties": {}},
            handler=status,
            outside=True,  # what they were asked to do may repeat what others wrote
            activity="Checking on the helpers",
        ),
    ]
