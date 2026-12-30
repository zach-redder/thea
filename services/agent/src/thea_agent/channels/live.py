"""What THEA is doing right now, for every screen that's open: rooms, spoken turns, and what she says unasked.

Screens only watch. Each has its own short queue; one that can't keep up is dropped and connects again.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, SerializeAsAny

MAX_BEHIND = 500


class LiveRemark(BaseModel):
    """She said something nobody asked for. It's already in that conversation."""

    type: Literal["remark"] = "remark"
    session_id: int
    text: str
    offer: str | None = None  # the protocol she's offering with it (runtime/offers.py)


class LiveOfferOver(BaseModel):
    """What she offered has been answered, or was let go."""

    type: Literal["offer_over"] = "offer_over"


class LiveMode(BaseModel):
    """She was switched. Screens follow at once; from the dashboard, they also stop her talking."""

    type: Literal["mode"] = "mode"
    mode: Literal["active", "private", "asleep", "off"]
    by: str  # "dashboard", or the channel it was said on


class LiveStop(BaseModel):
    """Zach said stop: whatever any screen is still saying ends too."""

    type: Literal["stop"] = "stop"


class LiveEyes(BaseModel):
    """Whether the camera in the room is on (ADR 0035). Every screen shows it."""

    type: Literal["eyes"] = "eyes"
    on: bool  # switched on; she may still have them closed, for private mode or hand control
    watching: bool
    problem: str | None = None


class LiveChanged(BaseModel):
    """She changed something, so pages that show it load it again."""

    type: Literal["changed"] = "changed"
    area: str  # the tool's group: habits, reminders, personal_records...
    title: str | None = None  # what to show for it, if anything: "Reminder set"
    detail: str | None = None


class LiveShow(BaseModel):
    """Something to look at while she talks: the weather, the day, a list she made."""

    type: Literal["show"] = "show"
    view: SerializeAsAny[BaseModel]  # tools/views.py


class JobView(BaseModel):
    """A background job, as the screen shows it."""

    id: str
    title: str
    state: Literal["running", "paused", "done", "failed"]
    steps: list[str]
    done: int
    now: str
    notes: list[str]
    report: str
    told: bool
    tell_at: datetime | None
    started_at: datetime
    ended_at: datetime | None


class LiveJobs(BaseModel):
    """All of her background jobs, whenever something about one changes."""

    type: Literal["jobs"] = "jobs"
    jobs: list[JobView]


class LiveProtocol(BaseModel):
    """Movie night, focus: which one is on now. None: back to normal."""

    type: Literal["protocol"] = "protocol"
    name: str | None
    once: bool = False  # it happens and is over; whatever was on stays on


class LiveFeed:
    def __init__(self) -> None:
        self._screens: set[asyncio.Queue[BaseModel | None]] = set()
        self._holograms: set[asyncio.Queue[BaseModel | None]] = set()

    @property
    def watched(self) -> bool:
        return bool(self._screens)

    @property
    def projected(self) -> bool:
        """Whether one of them is the hologram over the PC's screens, where instruments appear."""
        return bool(self._holograms & self._screens)

    def publish(self, event: BaseModel) -> None:
        for screen in list(self._screens):
            try:
                screen.put_nowait(event)
            except asyncio.QueueFull:
                self._screens.discard(screen)
                screen.get_nowait()
                screen.put_nowait(None)

    @contextmanager
    def watch(self, *, hologram: bool = False) -> Iterator[asyncio.Queue[BaseModel | None]]:
        """Events from now on. None: this screen fell behind, so it has to start over."""
        screen: asyncio.Queue[BaseModel | None] = asyncio.Queue(MAX_BEHIND)
        self._screens.add(screen)
        if hologram:
            self._holograms.add(screen)
        try:
            yield screen
        finally:
            self._holograms.discard(screen)
            self._screens.discard(screen)
