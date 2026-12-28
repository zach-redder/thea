"""The camera is on exactly while the agent wants it, and gives out a picture only of one person alone."""

import base64
import io
from collections.abc import Iterator

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr

from thea_contracts import LEASE_S, VisionEvent
from thea_vision.camera import CameraGone
from thea_vision.config import Settings, get_settings
from thea_vision.main import create_app
from thea_vision.scene import Thing
from thea_vision.watcher import RETRY_S, Watcher

HIM = Thing("person", 0.9, (200, 80, 420, 470))


class Room:
    """A pretend camera, and what's found in its pictures."""

    def __init__(self) -> None:
        self.things: list[Thing] = []
        self.open = False
        self.opened = 0
        self.missing = self.dark = False
        self.now = 1000.0
        self.told: list[VisionEvent] = []
        self.frames = 0

    def start(self) -> None:
        if self.missing:
            raise CameraGone("Another program is using the camera.")
        self.open, self.opened = True, self.opened + 1

    def read(self) -> np.ndarray:
        self.frames += 1
        frame = np.full((480, 640, 3), 0 if self.dark else 90, np.uint8)
        if not self.dark:
            frame[80:470, 200:420] = (200, 60, 30)
            frame[::7, :: 7 + self.frames % 5] = 200  # something always moves
        return frame

    def stop(self) -> None:
        self.open = False

    def find(self, frame: np.ndarray) -> list[Thing]:
        return self.things

    async def tell(self, event: VisionEvent) -> None:
        self.told.append(event)


@pytest.fixture
def room() -> Room:
    return Room()


@pytest.fixture
def watcher(room: Room) -> Watcher:
    return Watcher(room, room.find, room.tell, clock=lambda: room.now)


async def go(watcher: Watcher, room: Room, seconds: float) -> None:
    for _ in range(round(seconds * 2)):
        room.now += 0.5
        await watcher.step()


async def test_off_until_its_asked_for(watcher: Watcher, room: Room) -> None:
    await go(watcher, room, 5)
    assert not room.open and not watcher.status.watching
    watcher.want(True)
    await go(watcher, room, 1)
    assert room.open and watcher.status.watching
    watcher.want(False)
    await go(watcher, room, 0.5)
    assert not room.open


async def test_without_word_from_the_agent_it_goes_off(watcher: Watcher, room: Room) -> None:
    watcher.want(True)
    await go(watcher, room, LEASE_S - 5)
    assert room.open
    await go(watcher, room, 10)
    assert not room.open and room.opened == 1


async def test_a_camera_in_use_is_said_and_tried_again(watcher: Watcher, room: Room) -> None:
    room.missing = True
    watcher.want(True)
    await go(watcher, room, 2)
    assert watcher.status.problem == "Another program is using the camera." and not watcher.status.watching
    room.missing = False
    await go(watcher, room, RETRY_S + 1)
    assert room.open and watcher.status.problem is None


async def test_a_covered_lens_is_said(watcher: Watcher, room: Room) -> None:
    room.dark = True
    watcher.want(True)
    await go(watcher, room, 5)
    assert watcher.status.problem is not None and "dark" in watcher.status.problem


async def test_events_are_labels(watcher: Watcher, room: Room) -> None:
    watcher.want(True)
    room.things = [HIM]
    await go(watcher, room, 3)
    assert [e.label for e in room.told] == ["came"]


async def test_a_picture_only_of_him_alone_and_only_around_him(watcher: Watcher, room: Room) -> None:
    watcher.want(True)
    assert watcher.look() is None
    room.things = [HIM]
    await go(watcher, room, 3)
    still = watcher.look()
    assert still is not None
    picture = Image.open(io.BytesIO(base64.b64decode(still.image)))
    assert picture.format == "JPEG" and picture.width < 640
    room.things = [HIM, Thing("person", 0.3, (10, 100, 120, 400))]
    await go(watcher, room, 0.5)
    assert watcher.look() is None
    room.things = [HIM]
    watcher.want(False)
    await go(watcher, room, 120)
    assert watcher.look() is None


async def test_switched_off_it_forgets_what_it_saw(watcher: Watcher, room: Room) -> None:
    watcher.want(True)
    room.things = [HIM]
    await go(watcher, room, 3)
    watcher.want(False)
    await go(watcher, room, 1)
    assert not watcher.status.present
    watcher.want(True)
    await go(watcher, room, 3)
    assert [e.label for e in room.told] == ["came", "came"]


@pytest.fixture
def client(watcher: Watcher) -> Iterator[TestClient]:
    app = create_app(watcher)
    app.dependency_overrides[get_settings] = lambda: Settings(thea_api_token=SecretStr("t"))
    yield TestClient(app)


def test_the_token_is_needed_everywhere(client: TestClient) -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/eyes").status_code == 401
    assert client.post("/api/v1/eyes", json={"watch": True}).status_code == 401
    assert client.post("/api/v1/look").status_code == 401


def test_asked_over_http(client: TestClient, watcher: Watcher) -> None:
    key = {"Authorization": "Bearer t"}
    assert client.post("/api/v1/eyes", json={"watch": True}, headers=key).status_code == 200
    assert watcher.wanted
    assert client.get("/api/v1/eyes", headers=key).json()["watching"] is False
    assert client.post("/api/v1/look", headers=key).status_code == 409
