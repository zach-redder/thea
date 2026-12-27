"""Tool groups (thea.tools joined to thea.integrations) and the tool-call audit log (thea.tool_calls).

A thea.tools row is a capability group, e.g. `calendar_manage`; code defines the concrete tools in it.
The row decides whether the group is offered at all (both it and its integration enabled).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Table, insert, select, update
from sqlalchemy.orm import Session

from thea_db.models.thea import Integrations, ToolCalls, Tools

_tools = cast(Table, Tools.__table__)
_integrations = cast(Table, Integrations.__table__)
_calls = cast(Table, ToolCalls.__table__)

MAX_OUTPUT_CHARS = 4000  # the audit log keeps what she saw, trimmed; the full output isn't needed later


@dataclass(frozen=True)
class ToolGroup:
    id: int
    name: str
    enabled: bool  # this row and its integration (if any) are both enabled
    requires_confirm: bool
    integration: str | None
    connected: bool = False  # its integration has a signed-in account


@dataclass(frozen=True)
class ToolCallRow:
    id: int
    conversation_id: int | None
    tool: str
    arguments: dict[str, Any]
    status: str | None
    approved_by: str | None
    output: str | None
    created_at: datetime | None


def tool_groups(session: Session) -> dict[str, ToolGroup]:
    rows = session.execute(
        select(
            _tools.c.id,
            _tools.c.name,
            _tools.c.enabled,
            _tools.c.requires_confirm,
            _integrations.c.name.label("integration"),
            _integrations.c.enabled.label("integration_enabled"),
            _integrations.c.status.label("integration_status"),
        )
        .select_from(_tools.outerjoin(_integrations, _integrations.c.id == _tools.c.integration_id))
        .order_by(_tools.c.id)
    ).mappings()
    groups: dict[str, ToolGroup] = {}
    for r in rows:
        on = bool(r["enabled"]) and (r["integration"] is None or bool(r["integration_enabled"]))
        connected = r["integration_status"] == "connected"
        groups[r["name"]] = ToolGroup(r["id"], r["name"], on, bool(r["requires_confirm"]), r["integration"], connected)
    return groups


def set_requires_confirm(session: Session, name: str, on: bool) -> None:
    session.execute(update(_tools).where(_tools.c.name == name).values(requires_confirm=on))


def log_call(
    session: Session,
    *,
    conversation_id: int | None,
    tool_id: int | None,
    tool: str,
    arguments: dict[str, Any],
    status: str,
    at: datetime,
) -> int:
    # `tool_id` names the group row; the concrete tool rides in the arguments document.
    return int(
        session.execute(
            insert(_calls)
            .values(
                conversation_id=conversation_id,
                tool_id=tool_id,
                arguments={"tool": tool, "input": arguments},
                status=status,
                created_at=at,
                updated_at=at,
            )
            .returning(_calls.c.id)
        ).scalar_one()
    )


def finish_call(
    session: Session, call_id: int, *, status: str, approved_by: str | None, output: str | None, at: datetime
) -> None:
    result = None if output is None else {"output": output[:MAX_OUTPUT_CHARS]}
    session.execute(
        update(_calls)
        .where(_calls.c.id == call_id)
        .values(status=status, approved_by=approved_by, result=result, updated_at=at)
    )


def _call(r: Any) -> ToolCallRow:
    args = r["arguments"] or {}
    return ToolCallRow(
        id=r["id"],
        conversation_id=r["conversation_id"],
        tool=str(args.get("tool", "")),
        arguments=dict(args.get("input") or {}),
        status=r["status"],
        approved_by=r["approved_by"],
        output=(r["result"] or {}).get("output"),
        created_at=r["created_at"],
    )


def calls_for_conversation(session: Session, conversation_id: int) -> list[ToolCallRow]:
    rows = session.execute(
        select(_calls).where(_calls.c.conversation_id == conversation_id).order_by(_calls.c.id)
    ).mappings()
    return [_call(r) for r in rows]


def done_since(session: Session, tools: Sequence[str], since: datetime) -> list[ToolCallRow]:
    """What was really done with these tools, oldest first."""
    named = _calls.c.arguments["tool"].astext.in_(tools)
    rows = session.execute(
        select(_calls).where(named, _calls.c.status == "done", _calls.c.created_at >= since).order_by(_calls.c.id)
    ).mappings()
    return [_call(r) for r in rows]
