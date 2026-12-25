"""Desktop channel: the app in apps/desktop, for as long as its socket is open (docs/desktop.md, ADR 0016).

One app at a time; the newest wins. The agent only ever asks: the app shows Zach the request in its own
window and answers with what happened. Closing the app ends everything that was waiting.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from thea_agent.tools.registry import ToolFailure
from thea_contracts import (
    Caution,
    DesktopAction,
    DesktopAnswer,
    DesktopAsking,
    DesktopCancel,
    DesktopHello,
    DesktopNote,
    DesktopReport,
    DesktopRequest,
    DesktopResult,
    ToDesktop,
)

logger = logging.getLogger(__name__)

NOT_OPEN = "The THEA app isn't open on the computer."
CLOSED = "The THEA app closed before that was done."
QUESTION_FIRST = (
    "A question is waiting for Zach, so no mouse, keyboard or commands until it's answered: "
    "they could answer it. Tell them what it's waiting for."
)
KEEP_JOBS = 10


class DesktopApp(Protocol):
    async def send(self, message: ToDesktop) -> None: ...


class StopSignal(Protocol):
    async def stopped_since(self, moment: datetime) -> bool: ...

    async def pending_approvals(self) -> Sequence[object]: ...


@dataclass
class Job:
    """A coding session started on the PC. Kept in memory: a restart of the agent forgets it."""

    id: UUID
    task: str
    folder: str
    state: Literal["running", "done", "failed"] = "running"
    output: str = ""


@dataclass(frozen=True)
class Question:
    """What the app has on screen, waiting for a yes or no."""

    request_id: UUID
    age_s: float


async def _nobody(title: str, body: str) -> None: ...


class DesktopLink:
    def __init__(
        self, control: StopSignal, *, poll_s: float = 0.25, monotonic: Callable[[], float] = time.monotonic
    ) -> None:
        self._control = control
        self._poll_s = poll_s
        self._app: DesktopApp | None = None
        self._actions: frozenset[DesktopAction] = frozenset()
        self._waiting: dict[UUID, asyncio.Future[DesktopResult]] = {}
        self._monotonic = monotonic
        self._asking: tuple[UUID, float] | None = None  # the question on screen, and since when
        self.on_asking: Callable[[str], None] = lambda title: None  # so she can say it out loud
        self.jobs: list[Job] = []
        self.on_report: Callable[[str, str], Awaitable[None]] = _nobody

    @property
    def connected(self) -> bool:
        return self._app is not None

    def allows(self, action: DesktopAction) -> bool:
        return self._app is not None and action in self._actions

    def sees(self, app: DesktopApp) -> bool:
        """Whether this is the app in use, and it gives her any access at all."""
        return app is self._app and bool(self._actions)

    def attach(self, app: DesktopApp, hello: DesktopHello) -> None:
        if app is not self._app:
            self._drop_waiting()
        self._app, self._actions = app, frozenset(hello.actions)

    def detach(self, app: DesktopApp) -> None:
        if app is not self._app:
            return
        self._app, self._actions = None, frozenset()
        self._drop_waiting()

    def _drop_waiting(self) -> None:
        for future in self._waiting.values():
            if not future.done():
                future.set_exception(ToolFailure(CLOSED))
        for job in self.jobs:  # a coding session ends with the app that ran it
            if job.state == "running":
                job.state, job.output = "failed", CLOSED

    def receive(self, app: DesktopApp, result: DesktopResult) -> None:
        future = self._waiting.get(result.request_id) if app is self._app else None
        if future is not None and not future.done():
            future.set_result(result)

    @property
    def question(self) -> Question | None:
        if self._asking is None:
            return None
        request_id, since = self._asking
        return Question(request_id, self._monotonic() - since)

    def asking(self, app: DesktopApp, asked: DesktopAsking) -> None:
        if app is self._app and asked.request_id in self._waiting:
            self._asking = asked.request_id, self._monotonic()
            self.on_asking(asked.title)

    async def answer(self, yes: bool) -> bool:
        """Passes on what Zach said to the question on screen. False when there is none."""
        app, asking = self._app, self._asking
        if app is None or asking is None:
            return False
        self._asking = None
        await self._send(app, DesktopAnswer(request_id=asking[0], yes=yes))
        return self._app is app

    async def ask(
        self,
        action: DesktopAction,
        arguments: dict[str, Any],
        *,
        since: datetime,
        limit_s: float,
        caution: Caution = Caution.OUTSIDE,
    ) -> DesktopResult | Literal["stopped", "timeout"]:
        """`since`: when the turn began; a stop after that takes the question away."""
        app = self._app
        if app is None:
            raise ToolFailure(NOT_OPEN)
        if action not in self._actions:
            raise ToolFailure("That's switched off in the THEA app on the computer.")
        hands = action is DesktopAction.INPUT
        # A command can press keys too. One already running is left to finish: half done is worse.
        if (hands or action is DesktopAction.COMMAND) and await self._control.pending_approvals():
            raise ToolFailure(QUESTION_FIRST)
        request = DesktopRequest(action=action, arguments=arguments, caution=caution)
        loop = asyncio.get_running_loop()
        future: asyncio.Future[DesktopResult] = loop.create_future()
        self._waiting[request.id] = future
        deadline = loop.time() + limit_s
        ended = False
        try:
            await self._send(app, request)
            while True:
                done, _ = await asyncio.wait({future}, timeout=self._poll_s)
                if done:
                    ended = True
                    return future.result()
                if await self._control.stopped_since(since):
                    return "stopped"
                if hands and await self._control.pending_approvals():
                    raise ToolFailure(QUESTION_FIRST)
                if loop.time() >= deadline:
                    return "timeout"
        finally:
            del self._waiting[request.id]
            if self._asking is not None and self._asking[0] == request.id:
                self._asking = None
            if not ended and app is self._app:
                await self._send(app, DesktopCancel(request_id=request.id))

    async def _send(self, app: DesktopApp, message: ToDesktop) -> None:
        try:
            await app.send(message)
        except Exception as err:  # the socket went away between two messages
            logger.warning("couldn't reach the desktop app (%s)", type(err).__name__)
            self.detach(app)

    async def note(self, title: str, body: str, tag: str = "thea") -> bool:
        """On the PC's screen, if the app is there to show it."""
        app = self._app
        if app is None:
            return False
        await self._send(app, DesktopNote(title=title, body=body, tag=tag))
        return self._app is app

    def started(self, request_id: UUID, task: str, folder: str) -> None:
        self.jobs = [*self.jobs, Job(request_id, task, folder)][-KEEP_JOBS:]

    async def report(self, app: DesktopApp, report: DesktopReport) -> None:
        job = next((j for j in self.jobs if j.id == report.request_id), None) if app is self._app else None
        if job is None:
            return
        job.state, job.output = ("done" if report.ok else "failed"), report.output
        await self.on_report("Claude Code is done" if report.ok else "Claude Code stopped", job.task)
