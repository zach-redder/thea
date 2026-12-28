"""Has the camera while the agent wants it, looks twice a second, and says what changed. Nothing is written down.

The agent has to keep asking (LEASE_S): if it's gone, nobody could switch the camera off.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

from PIL import Image

from thea_contracts import LEASE_S, EyesStatus, Still, VisionEvent
from thea_vision.camera import CameraGone
from thea_vision.scene import SURE, Frame, Scene, Thing

logger = logging.getLogger(__name__)

LOOK_EVERY_S = 0.5
RETRY_S = 15.0
DARK = 8.0  # of 255, on average
DARK_AFTER_S = 3.0
STALE_S = 3.0
AROUND = 0.35  # of the person's size, on each side
MOST = 768  # pixels on the longer side
TOO_DARK = "It's too dark to see anything, or the lens is covered."


class Camera(Protocol):
    def start(self) -> None: ...
    def read(self) -> Frame: ...
    def stop(self) -> None: ...


class Watcher:
    def __init__(
        self,
        camera: Camera,
        find: Callable[[Frame], list[Thing]],
        tell: Callable[[VisionEvent], Awaitable[None]],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._camera, self._find, self._tell, self._clock = camera, find, tell, clock
        self._scene = Scene()
        self._asked_at: float | None = None
        self._open = False
        self._problem: str | None = None
        self._try_again = float("-inf")
        self._dark_since: float | None = None
        self._last: tuple[Frame, list[Thing], float] | None = None
        self._one = asyncio.Lock()

    @property
    def wanted(self) -> bool:
        return self._asked_at is not None and self._clock() - self._asked_at < LEASE_S

    @property
    def status(self) -> EyesStatus:
        return EyesStatus(
            watching=self._open, problem=self._problem, present=self._scene.present, company=self._scene.company
        )

    def want(self, watch: bool) -> None:
        self._asked_at = self._clock() if watch else None

    async def run(self) -> None:
        try:
            while True:
                try:
                    await self.step()
                except Exception as err:  # the next look may work; never what was seen
                    logger.warning("a look failed (%s)", type(err).__name__)
                await asyncio.sleep(LOOK_EVERY_S)
        finally:
            self._camera.stop()

    async def step(self) -> None:
        async with self._one:
            events = await self._look_once()
        for event in events:
            await self._tell(event)

    async def _look_once(self) -> list[VisionEvent]:
        if not self.wanted:
            await self._close(None)
            return []
        if not self._open:
            if self._clock() < self._try_again:
                return []
            try:
                await asyncio.to_thread(self._camera.start)
            except CameraGone as err:
                await self._close(str(err))
                return []
            self._open, self._problem = True, None
        try:
            frame = await asyncio.to_thread(self._camera.read)
            things = await asyncio.to_thread(self._find, frame)
        except CameraGone as err:
            await self._close(str(err))
            return []
        if not self.wanted:  # switched off during the look
            await self._close(None)
            return []
        now = self._clock()
        self._last = (frame, things, now)
        if float(frame[::16, ::16].mean()) < DARK:
            self._dark_since = self._dark_since if self._dark_since is not None else now
            if now - self._dark_since >= DARK_AFTER_S:
                self._problem = TOO_DARK
        else:
            self._dark_since = self._problem = None
        return self._scene.update(things, frame, now)

    async def _close(self, problem: str | None) -> None:
        """What was seen is forgotten with it."""
        self._problem = problem
        self._try_again = self._clock() + RETRY_S if problem else float("-inf")
        self._last = self._dark_since = None
        if self._open or problem:
            await asyncio.to_thread(self._camera.stop)
        if self._open:
            self._scene = Scene()
        self._open = False

    def look(self) -> Still | None:
        """The one person who's there, and a little around them. None: nobody, not alone, or not now."""
        if self._last is None or not self.wanted:
            return None
        frame, things, at = self._last
        now = self._clock()
        if now - at > STALE_S or not self._scene.may_look(now):
            return None
        people = [t for t in things if t.name == "person" and t.score >= SURE]
        left, top, right, bottom = max(people, key=lambda t: (t.box[2] - t.box[0]) * (t.box[3] - t.box[1])).box
        wide, high = int((right - left) * AROUND), int((bottom - top) * AROUND)
        part = frame[max(0, top - high) : bottom + high, max(0, left - wide) : right + wide, ::-1]
        picture = Image.fromarray(part.copy())
        picture.thumbnail((MOST, MOST))
        out = io.BytesIO()
        picture.save(out, "JPEG", quality=80)
        return Still(image=base64.b64encode(out.getvalue()).decode(), holding=self._scene.holding)
