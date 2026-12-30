"""Tool registry: the single place the runtime discovers tools.

Code supplies each tool (schema, handler, whether it writes); the DB decides whether it's offered.
A thea.tools row is a capability group (`calendar_manage`); every tool names its group, and a group
is offered only when its row and its integration are enabled. Tools for unconfigured integrations
never reach the model (every offered tool costs tokens on every call).

Confirmation (ADR 0013): a tool that changes anything outside THEA requires Zach's approval. The
only exception is a write marked `act_then_tell` (harmless, reversible: a timer, the lights) whose
group row has requires_confirm turned off, and even that asks if it's `wary` and the turn has read
something other people wrote (ADR 0017), unless Zach has set her to relaxed (ADR 0025). Reads never ask.
For desktop tools (`asks_elsewhere`) the app on the PC decides and asks.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from thea_db.repositories.tool_repo import ToolGroup

PC_GROUP = "desktop_control"


@dataclass
class ToolContext:
    session_id: int
    now: datetime
    timezone: str | None
    location: str | None
    # `outside` tools that have run in this turn; the executor adds to it.
    read_outside: set[str] = field(default_factory=set)
    relaxed: bool = False  # what she has read doesn't make her ask more; the executor sets it
    went_private: bool = False  # a tool switched her to private during this turn
    job: str | None = None  # the background job this is part of


class ToolFailure(RuntimeError):
    """A failure the tool can explain in a sentence ("Google isn't connected"); shown to the model as is."""


class ToolDeclined(RuntimeError):
    """Asked somewhere else (the desktop app) and not agreed to: denied, timeout or stopped."""

    def __init__(self, decision: Literal["denied", "timeout", "stopped"]) -> None:
        super().__init__(decision)
        self.decision = decision


class ToolOutput(str):
    """What a tool says, with a picture for the model to look at (base64 JPEG)."""

    image: str | None
    view: BaseModel | None  # what the screen shows with it (tools/views.py)
    asked: bool  # for `asks_elsewhere` tools: whether Zach was really asked

    def __new__(
        cls, text: str, image: str | None = None, *, asked: bool = True, view: BaseModel | None = None
    ) -> ToolOutput:
        output = super().__new__(cls, text)
        output.image, output.asked, output.view = image, asked, view
        return output


ToolHandler = Callable[[dict[str, Any], ToolContext], Awaitable[str]]


def is_relaxed(groups: Mapping[str, ToolGroup]) -> bool:
    """The switch in Settings: the desktop row's requires_confirm. Without the row she's careful."""
    pc = groups.get(PC_GROUP)
    return pc is not None and not pc.requires_confirm


def _always_available() -> bool:
    return True


def default_summary(args: dict[str, Any]) -> str:
    return ", ".join(f"{k}: {v}" for k, v in args.items())


@dataclass(frozen=True)
class ToolSpec:
    name: str
    group: str  # the thea.tools row that switches it on
    description: str
    input_schema: dict[str, Any]
    handler: ToolHandler
    writes: bool = False
    act_then_tell: bool = False
    # What it returns may be written by other people, so it may try to steer her. Not said: a read counts as such.
    outside: bool | None = None
    wary: bool = False  # an act_then_tell write that asks anyway once such text was read this turn
    activity: str = "Working on it"  # shown while it runs ("Checking the weather")
    summarize: Callable[[dict[str, Any]], str] = default_summary  # the approval card's one line
    is_available: Callable[[], bool] = _always_available
    keep_output: bool = True  # False: the audit log records the call but not what came back (bank data)
    asks_elsewhere: bool = False  # the handler asks Zach itself, on the device it acts on (the desktop app)
    timeout_s: float | None = None  # None: the executor's usual limit
    needs_connection: bool = False  # offered only while its integration's account is signed in

    def requires_confirm(self, group: ToolGroup | None, *, read_outside: bool = False) -> bool:
        if not self.writes or self.asks_elsewhere:
            return False
        if self.wary and read_outside:
            return True
        if self.act_then_tell and group is not None and not group.requires_confirm:
            return False
        return True

    @property
    def brings_outside_text(self) -> bool:
        return not self.writes if self.outside is None else self.outside

    def definition(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


class ToolRegistry:
    def __init__(self, specs: Iterable[ToolSpec] = ()) -> None:
        self._tools: dict[str, ToolSpec] = {}
        for spec in specs:
            self.register(spec)

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"tool already registered: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def all(self) -> list[ToolSpec]:
        return sorted(self._tools.values(), key=lambda s: s.name)

    def offerable(self, groups: dict[str, ToolGroup]) -> list[str]:
        """Names of tools that may be offered now, sorted so the list is byte-stable."""
        return [
            s.name
            for s in self.all()
            if (g := groups.get(s.group)) is not None
            and g.enabled
            and (g.connected or not s.needs_connection)
            and s.is_available()
        ]

    def definitions(self, names: Iterable[str]) -> list[dict[str, Any]]:
        wanted = set(names)
        return [s.definition() for s in self.all() if s.name in wanted]
