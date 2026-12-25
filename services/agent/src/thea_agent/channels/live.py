"""What THEA is doing right now, for every screen that's open: rooms, spoken turns, and what she says unasked.

Screens only watch. Each has its own short queue; one that can't keep up is dropped and connects again.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from pydantic import BaseModel

MAX_BEHIND = 500


class LiveRemark(BaseModel):
    """She said something nobody asked for. It's already in that conversation."""

    type: Literal["remark"] = "remark"
    session_id: int
    text: str


class LiveMode(BaseModel):
    """She was switched. Screens follow at once; from the dashboard, they also stop her talking."""

    type: Literal["mode"] = "mode"
    mode: Literal["active", "private", "asleep", "off"]
    by: str  # "dashboard", or the channel it was said on


class LiveStop(BaseModel):
    """Zach said stop: whatever any screen is still saying ends too."""

    type: Literal["stop"] = "stop"


class LiveChanged(BaseModel):
    """She changed something, so pages that show it load it again."""

    type: Literal["changed"] = "changed"
    area: str  # the tool's group: habits, reminders, personal_records...


class LiveFeed:
    def __init__(self) -> None:
        self._screens: set[asyncio.Queue[BaseModel | None]] = set()

    @property
    def watched(self) -> bool:
        return bool(self._screens)

    def publish(self, event: BaseModel) -> None:
        for screen in list(self._screens):
            try:
                screen.put_nowait(event)
            except asyncio.QueueFull:
                self._screens.discard(screen)
                screen.get_nowait()
                screen.put_nowait(None)

    @contextmanager
    def watch(self) -> Iterator[asyncio.Queue[BaseModel | None]]:
        """Events from now on. None: this screen fell behind, so it has to start over."""
        screen: asyncio.Queue[BaseModel | None] = asyncio.Queue(MAX_BEHIND)
        self._screens.add(screen)
        try:
            yield screen
        finally:
            self._screens.discard(screen)
