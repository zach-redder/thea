"""The camera on this computer. Windows lets one program have it at a time."""

from __future__ import annotations

import sys
from typing import Any

from thea_vision.scene import Frame

WIDTH, HEIGHT = 1280, 720
BUSY = "Another program is using the camera, or there isn't one."


class CameraGone(Exception):
    """There's no picture. The message is safe to show."""


class Webcam:
    """`steady`: every picture, one after the other, instead of a look now and then."""

    def __init__(self, index: int = 0, *, steady: bool = False) -> None:
        self._index = index
        self._steady = steady
        self._camera: Any = None

    def start(self) -> None:
        try:
            import cv2
        except ImportError as err:
            raise CameraGone("The camera software isn't installed (just setup).") from err
        camera = cv2.VideoCapture(self._index, cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
        if self._steady:  # uncompressed, a webcam manages this size only a few times a second
            camera.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*"MJPG"))
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, WIDTH)
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, HEIGHT)
        camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if not camera.isOpened() or not camera.read()[0]:
            camera.release()
            raise CameraGone(BUSY)
        self._camera = camera

    def read(self) -> Frame:
        if self._camera is None:
            raise CameraGone(BUSY)
        if not self._steady:
            self._camera.grab()  # the one that was waiting is from the last look
        ok, frame = self._camera.read()
        if not ok:
            raise CameraGone(BUSY)
        return frame  # type: ignore[no-any-return]

    def stop(self) -> None:
        if self._camera is not None:
            self._camera.release()
            self._camera = None
