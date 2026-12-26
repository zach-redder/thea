"""Runs one tool call for the turn loop: gate -> (approval) -> handler -> audit -> fenced result.

- A tool that isn't registered, isn't offered in this session, or whose group is switched off,
  fails plainly. The model can't call its way past the registry.
- Writes wait for Zach (see ToolSpec.requires_confirm). No answer by the deadline, a stop, or a
  "no" all mean it doesn't happen; this holds even when the call was provoked by injected text.
- Every call is written to thea.tool_calls before it runs and finished after.
- Output is wrapped as untrusted data before the model sees it.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections.abc import AsyncIterator, Callable, Collection, Coroutine
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from jsonschema import Draft202012Validator
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.llm.claude_client import ToolUse
from thea_agent.tools.cards import Card, card
from thea_agent.tools.registry import (
    ToolContext,
    ToolDeclined,
    ToolFailure,
    ToolOutput,
    ToolRegistry,
    ToolSpec,
    is_relaxed,
)
from thea_db.control_store import ControlStore, Decision, PendingApproval
from thea_db.db import transaction
from thea_db.repositories import tool_repo
from thea_db.repositories.tool_repo import ToolGroup

logger = logging.getLogger(__name__)

APPROVAL_TIMEOUT_S = 120.0
TOOL_TIMEOUT_S = 20.0
POLL_S = 0.25
MAX_RESULT_CHARS = 8000
_FENCE = re.compile(r"<\s*/?\s*tool_output", re.IGNORECASE)

DECLINED = {
    "denied": "Zach said no, so it wasn't done. Don't retry it unless he asks.",
    "timeout": "Zach didn't answer in time, so it wasn't done. Don't retry it unless he asks.",
    "stopped": "Zach hit stop, so it wasn't done.",
}


@dataclass(frozen=True)
class ToolStarted:
    session_id: int
    call_id: str
    name: str
    activity: str


@dataclass(frozen=True)
class ApprovalRequested:
    session_id: int
    approval: PendingApproval


@dataclass(frozen=True)
class ToolFinished:
    session_id: int
    call_id: str
    name: str
    status: str  # done | error | denied | timeout | stopped | unavailable


@dataclass(frozen=True)
class ToolOutcome:
    tool_use_id: str
    content: str
    is_error: bool
    image: str | None = None

    def block(self) -> dict[str, Any]:
        content: str | list[dict[str, Any]] = self.content
        if self.image is not None:
            source = {"type": "base64", "media_type": "image/jpeg", "data": self.image}
            content = [{"type": "text", "text": self.content}, {"type": "image", "source": source}]
        return {
            "type": "tool_result",
            "tool_use_id": self.tool_use_id,
            "content": content,
            "is_error": self.is_error,
        }


ToolEvent = ToolStarted | ApprovalRequested | ToolFinished | ToolOutcome


def fence(tool: str, text: str) -> str:
    """Outside content is data: wrap it, and neutralize anything that could close the wrapper early."""
    body = _FENCE.sub("‹tool_output", text)
    if len(body) > MAX_RESULT_CHARS:
        body = body[: MAX_RESULT_CHARS - 1] + "…"
    return f'<tool_output tool="{tool}">\n{body}\n</tool_output>'


class ToolExecutor:
    def __init__(
        self,
        registry: ToolRegistry,
        session_factory: sessionmaker[Session],
        control: ControlStore,
        *,
        clock: Callable[[], datetime],
        approval_timeout_s: float = APPROVAL_TIMEOUT_S,
        tool_timeout_s: float = TOOL_TIMEOUT_S,
        poll_s: float = POLL_S,
        on_waiting: Callable[[PendingApproval], Coroutine[Any, Any, None]] | None = None,
        on_changed: Callable[[str, Card | None], None] | None = None,
        on_view: Callable[[BaseModel], None] | None = None,
    ) -> None:
        """`on_changed` hears the group of every tool that has just changed something, and what to show for it.
        `on_view` gets the picture that comes with an answer."""
        self._on_view = on_view
        self._on_changed = on_changed
        self._registry = registry
        self._factory = session_factory
        self._control = control
        self._clock = clock
        self._approval_timeout_s = approval_timeout_s
        self._tool_timeout_s = tool_timeout_s
        self._poll_s = poll_s
        self._on_waiting = on_waiting

    @property
    def registry(self) -> ToolRegistry:
        return self._registry

    async def stopped(self, turn_started: datetime) -> bool:
        return await self._control.stopped_since(turn_started)

    async def run(
        self,
        call: ToolUse,
        *,
        ctx: ToolContext,
        groups: dict[str, ToolGroup],
        offered: Collection[str],
        turn_started: datetime,
    ) -> AsyncIterator[ToolEvent]:
        spec = self._registry.get(call.name)
        group = groups.get(spec.group) if spec else None
        if spec is None or call.name not in offered or group is None or not group.enabled:
            yield ToolFinished(ctx.session_id, call.id, call.name, "unavailable")
            yield ToolOutcome(call.id, "That tool isn't available right now.", is_error=True)
            return

        if await self._control.stopped_since(turn_started):
            yield ToolFinished(ctx.session_id, call.id, call.name, "stopped")
            yield ToolOutcome(call.id, DECLINED["stopped"], is_error=True)
            return

        problem = invalid_arguments(spec, call.input)
        if problem is not None:
            # Rejected before any approval: what he approves is exactly what the schema allows, nothing extra.
            yield ToolFinished(ctx.session_id, call.id, call.name, "error")
            yield ToolOutcome(call.id, f"Those arguments don't fit the tool: {problem}", is_error=True)
            return

        yield ToolStarted(ctx.session_id, call.id, spec.name, spec.activity)
        call_row = await asyncio.to_thread(self._log, ctx.session_id, group.id, spec.name, call.input)

        approved_by = "policy"
        ctx.relaxed = is_relaxed(groups)
        if spec.requires_confirm(group, read_outside=bool(ctx.read_outside) and not ctx.relaxed):
            approval = PendingApproval(
                id=uuid.uuid4().hex,
                session_id=ctx.session_id,
                tool=spec.name,
                summary=_summary(spec, call.input),
                arguments=call.input,
                expires_at=self._clock() + timedelta(seconds=self._approval_timeout_s),
            )
            await self._control.open_approval(approval)
            yield ApprovalRequested(ctx.session_id, approval)
            waiting = asyncio.create_task(self._tell(approval))
            try:
                decision = await self._await_decision(approval.id, turn_started)
            finally:
                waiting.cancel()
            if decision != "approved":
                await asyncio.to_thread(self._finish, call_row, "denied", _who(decision), None)
                yield ToolFinished(ctx.session_id, call.id, spec.name, decision)
                yield ToolOutcome(call.id, DECLINED[decision], is_error=True)
                return
            approved_by = "zach"
            if await self._control.stopped_since(turn_started):  # a stop that landed just after the yes
                await asyncio.to_thread(self._finish, call_row, "denied", "zach", None)
                yield ToolFinished(ctx.session_id, call.id, spec.name, "stopped")
                yield ToolOutcome(call.id, DECLINED["stopped"], is_error=True)
                return

        if spec.brings_outside_text:
            ctx.read_outside.add(spec.name)
        try:
            status, text = await self._execute(spec, call.input, ctx)
        except ToolDeclined as err:
            decision = err.decision
            by = "timeout" if decision == "timeout" else "zach"
            await asyncio.to_thread(self._finish, call_row, "denied", by, None)
            yield ToolFinished(ctx.session_id, call.id, spec.name, decision)
            yield ToolOutcome(call.id, DECLINED[decision], is_error=True)
            return
        image = text.image if isinstance(text, ToolOutput) else None
        if spec.asks_elsewhere and status == "done" and (not isinstance(text, ToolOutput) or text.asked):
            approved_by = "zach"
        await asyncio.to_thread(self._finish, call_row, status, approved_by, text if spec.keep_output else None)
        if spec.writes and status == "done" and self._on_changed is not None:
            self._on_changed(spec.group, card(spec, call.input))
        if isinstance(text, ToolOutput) and text.view is not None and self._on_view is not None:
            self._on_view(text.view)
        yield ToolFinished(ctx.session_id, call.id, spec.name, status)
        yield ToolOutcome(call.id, fence(spec.name, text), is_error=status != "done", image=image)

    async def _tell(self, approval: PendingApproval) -> None:
        if self._on_waiting is None:
            return
        try:
            await self._on_waiting(approval)
        except Exception as err:  # reaching the phone is a courtesy; the approval still shows on screen
            logger.warning("couldn't announce an approval (%s)", type(err).__name__)

    async def _await_decision(self, approval_id: str, turn_started: datetime) -> Decision:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._approval_timeout_s
        while True:
            decided = await self._control.decision(approval_id)
            if decided is not None:
                return decided
            if await self._control.stopped_since(turn_started):
                await self._control.decide(approval_id, "stopped")
            elif loop.time() >= deadline:
                await self._control.decide(approval_id, "timeout")
            else:
                await asyncio.sleep(self._poll_s)
                continue
            # Someone else may have won the race (a click at the last moment): read what counts.
            final = await self._control.decision(approval_id)
            return final if final is not None else "timeout"

    async def _execute(self, spec: ToolSpec, args: dict[str, Any], ctx: ToolContext) -> tuple[str, str]:
        try:
            async with asyncio.timeout(spec.timeout_s or self._tool_timeout_s):
                return "done", await spec.handler(args, ctx)
        except ToolDeclined:
            raise
        except ToolFailure as err:
            return "error", str(err)
        except TimeoutError:
            return "error", "That took too long, so I gave up on it."
        except Exception as err:  # type only: provider errors can echo request data
            logger.warning("tool %s failed (%s)", spec.name, type(err).__name__)
            return "error", "That didn't work; something went wrong on the way."

    def _log(self, session_id: int, tool_id: int, tool: str, args: dict[str, Any]) -> int:
        with transaction(self._factory) as session:
            return tool_repo.log_call(
                session,
                conversation_id=session_id or None,  # 0: a button, not a conversation
                tool_id=tool_id,
                tool=tool,
                arguments=args,
                status="pending",
                at=self._clock(),
            )

    def _finish(self, call_id: int, status: str, approved_by: str | None, output: str | None) -> None:
        with transaction(self._factory) as session:
            tool_repo.finish_call(
                session, call_id, status=status, approved_by=approved_by, output=output, at=self._clock()
            )


def invalid_arguments(spec: ToolSpec, args: Any) -> str | None:
    """None if `args` fits the tool's schema; undeclared fields are refused even if the schema forgot to say so."""
    schema = {**spec.input_schema, "additionalProperties": False}
    error = next(iter(Draft202012Validator(schema).iter_errors(args)), None)
    return None if error is None else error.message[:200]


def _who(decision: Decision) -> str:
    return {"denied": "zach", "timeout": "timeout", "stopped": "zach", "approved": "zach"}[decision]


def _summary(spec: ToolSpec, args: dict[str, Any]) -> str:
    try:
        return spec.summarize(args)
    except Exception:  # a summary is a courtesy; a bad argument shape shouldn't block the approval
        return spec.name
