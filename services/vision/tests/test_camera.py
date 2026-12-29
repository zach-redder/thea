"""How the webcam is read, with a made-up one."""

import sys
from types import SimpleNamespace
from typing import Any

import pytest

from thea_vision.camera import Webcam


class Fake:
    def __init__(self) -> None:
        self.at = 0
        self.asked: list[tuple[int, float]] = []

    def set(self, what: int, value: float) -> None:
        self.asked.append((what, value))

    def isOpened(self) -> bool:  # noqa: N802 -- cv2's name
        return True

    def grab(self) -> bool:
        self.at += 1
        return True

    def read(self) -> tuple[bool, int]:
        self.at += 1
        return True, self.at

    def release(self) -> None: ...


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Fake:
    it = Fake()
    cv2: Any = SimpleNamespace(
        VideoCapture=lambda *_: it, VideoWriter=SimpleNamespace(fourcc=lambda *_: 99),
        CAP_DSHOW=700, CAP_ANY=0, CAP_PROP_FOURCC=6,
        CAP_PROP_FRAME_WIDTH=3, CAP_PROP_FRAME_HEIGHT=4, CAP_PROP_BUFFERSIZE=38, CAP_PROP_FPS=5,
    )  # fmt: skip
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    return it


def test_a_look_now_and_then_skips_the_old_picture(fake: Fake) -> None:
    camera = Webcam()
    camera.start()
    assert [camera.read(), camera.read()] == [3, 5]
    assert (6, 99) not in fake.asked


def test_following_the_eyes_takes_every_picture(fake: Fake) -> None:
    camera = Webcam(steady=True)
    camera.start()
    assert [camera.read(), camera.read()] == [2, 3]
    assert (6, 99) in fake.asked  # uncompressed, a webcam manages 720p only a few times a second
