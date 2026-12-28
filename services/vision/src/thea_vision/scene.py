"""What has changed in front of the camera: found things in, labels out (ADR 0035).

Coming and going, a second person, other clothes, something new in hand, getting up. Each has to last a moment before it
counts, because the detector sometimes sees what isn't there. One thing works the other way round: whatever might be a
second person stops every picture at once, and for a while after.

It knows that somebody is there, never who.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from thea_contracts import VisionEvent

Frame = np.ndarray[Any, np.dtype[np.uint8]]  # height, width, blue-green-red
Box = tuple[int, int, int, int]  # left, top, right, bottom

SURE = 0.55
MAYBE = 0.25  # enough to stop taking pictures, not enough to say someone's there
SMALLEST = 0.2  # of the picture's height; less is a figure on a shelf or a face on a poster
THERE_LOOKS = 3
HELD_LOOKS = 4
LEFT_AFTER_S = 20.0
ALONE_AFTER_S = 60.0
STEADY_S = 10.0
PUT_DOWN_AFTER_S = 10.0
BETWEEN_MOVES_S = 30.0
OTHER_CLOTHES = 25.0
CARRIED = frozenset(
    "backpack umbrella handbag tie suitcase frisbee skis snowboard skateboard surfboard kite".split()
    + ["sports ball", "baseball bat", "baseball glove", "tennis racket", "teddy bear", "book", "cup", "bottle"]
    + ["wine glass", "pizza", "cake", "banana", "apple", "sandwich", "cell phone", "hair drier", "scissors"]
)
# Always on a desk and in every hand: seen, but no news by themselves.
EVERYDAY = frozenset({"cell phone", "cup", "bottle", "book", "scissors", "wine glass"})


@dataclass(frozen=True)
class Thing:
    name: str
    score: float
    box: Box


def torso(frame: Frame, box: Box) -> Frame:
    left, top, right, bottom = box
    width, height = right - left, bottom - top
    part = frame[
        max(0, top + int(height * 0.35)) : max(0, top + int(height * 0.8)),
        max(0, left + int(width * 0.25)) : max(0, right - int(width * 0.25)),
    ]
    return part[::3, ::3]


def _colors(pixels: Frame) -> tuple[Any, Any, Any]:
    """Brightness and the two color differences, as video has them."""
    b, g, r = (pixels[..., i].astype(np.float32) for i in range(3))
    y = 0.299 * r + 0.587 * g + 0.114 * b
    return y, (r - y) * 0.713 + 128, (b - y) * 0.564 + 128


def dressed(pixels: Frame) -> bool:
    """False if most of it has the colors of skin. Beige shirts pay for that: no picture is the safe mistake."""
    if pixels.size == 0:
        return False
    _, red, blue = _colors(pixels)
    skin = (red > 135) & (red < 180) & (blue > 85) & (blue < 130)
    return float(skin.mean()) < 0.5


def _look(frame: Frame, box: Box) -> Any:
    """The clothes as three numbers. Brightness counts against the room's, so a lamp doesn't change a shirt."""
    pixels = torso(frame, box)
    if pixels.size == 0:
        return None
    y, red, blue = _colors(pixels)
    room, _, _ = _colors(frame[::8, ::8])
    return np.array([(np.median(y) - room.mean()) * 0.5, np.median(red), np.median(blue)])


def _where(frame: Frame, box: Box) -> tuple[float, float]:
    height, width = frame.shape[:2]
    return (box[0] + box[2]) / 2 / width, box[1] / height


def _by(person: Box, thing: Box) -> bool:
    left, top, right, bottom = person
    room = (right - left) * 0.1
    x, y = (thing[0] + thing[2]) / 2, (thing[1] + thing[3]) / 2
    return left - room <= x <= right + room and top <= y <= bottom


class Scene:
    def __init__(self) -> None:
        self.present = self.company = False
        self._seen_looks = self._more_looks = 0
        self._seen_at = self._more_at = float("-inf")
        self._alone_now = self._dressed = False
        self._held: dict[str, tuple[int, float]] = {}  # looks, and when last
        self._told: set[str] = set()  # while he's here, a thing is news once
        self._clothes: Any = None
        self._place: tuple[float, float] | None = None
        self._other_since: float | None = None
        self._moved_since: float | None = None
        self._moved_at = float("-inf")

    @property
    def holding(self) -> list[str]:
        return sorted(name for name, (looks, _) in self._held.items() if looks >= HELD_LOOKS)

    def may_look(self, now: float) -> bool:
        """One person, nobody else for a while, and dressed."""
        return self.present and self._alone_now and self._dressed and now - self._more_at >= ALONE_AFTER_S

    def update(self, things: list[Thing], frame: Frame, now: float) -> list[VisionEvent]:
        smallest = frame.shape[0] * SMALLEST
        maybe = [t for t in things if t.name == "person" and t.score >= MAYBE and t.box[3] - t.box[1] >= smallest]
        sure = [t for t in maybe if t.score >= SURE]
        person = max(sure, key=lambda t: (t.box[2] - t.box[0]) * (t.box[3] - t.box[1]), default=None)
        self._alone_now = person is not None and len(maybe) == 1
        self._dressed = person is not None and dressed(torso(frame, person.box))
        events = self._company(len(maybe), now)
        if person is None:
            self._seen_looks = 0
            if self.present and now - self._seen_at >= LEFT_AFTER_S:
                self._gone()
                events.append(VisionEvent(label="left"))
            return events
        self._seen_at, self._seen_looks = now, self._seen_looks + 1
        carried = self._carried(person, things, now)
        if not self.present:
            if self._seen_looks < THERE_LOOKS:
                return events
            self.present = True
            holding = sorted(n for n, (looks, _) in self._held.items() if looks >= THERE_LOOKS)
            self._told.update(holding)
            self._clothes, self._place = _look(frame, person.box), _where(frame, person.box)
            return [*events, VisionEvent(label="came", holding=holding)]
        if carried:
            events.append(VisionEvent(label="holding", holding=carried))
        if self._alone_now:  # with two of them it may be the other one
            if self._changed(frame, person.box, now):
                events.append(VisionEvent(label="changed", holding=self.holding))
            if self._moved(frame, person.box, now):
                events.append(VisionEvent(label="moved", holding=self.holding))
        return events

    def _gone(self) -> None:
        self.present = False
        self._held.clear()
        self._told.clear()
        self._clothes = self._place = self._other_since = self._moved_since = None

    def _company(self, people: int, now: float) -> list[VisionEvent]:
        if people > 1:
            self._more_at, self._more_looks = now, self._more_looks + 1
            if not self.company and self._more_looks >= THERE_LOOKS:
                self.company = True
                return [VisionEvent(label="company")]
            return []
        self._more_looks = 0
        if self.company and now - self._more_at >= ALONE_AFTER_S:
            self.company = False
            return [VisionEvent(label="alone")]
        return []

    def _carried(self, person: Thing, things: list[Thing], now: float) -> list[str]:
        for name in {t.name for t in things if t.name in CARRIED and t.score >= 0.4 and _by(person.box, t.box)}:
            self._held[name] = (self._held.get(name, (0, now))[0] + 1, now)
        self._held = {n: held for n, held in self._held.items() if now - held[1] < PUT_DOWN_AFTER_S}
        new = [n for n in self.holding if n not in self._told and n not in EVERYDAY]
        self._told.update(new)
        return new

    def _changed(self, frame: Frame, box: Box, now: float) -> bool:
        clothes = _look(frame, box)
        if clothes is None or self._clothes is None:
            self._clothes = clothes
            return False
        if float(np.linalg.norm(clothes - self._clothes)) < OTHER_CLOTHES:
            self._other_since = None
            self._clothes = self._clothes * 0.98 + clothes * 0.02  # daylight goes slowly
            return False
        self._other_since = self._other_since if self._other_since is not None else now
        if now - self._other_since < STEADY_S:
            return False
        self._clothes, self._other_since = clothes, None
        return True

    def _moved(self, frame: Frame, box: Box, now: float) -> bool:
        x, y = _where(frame, box)
        if self._place is None:
            self._place = (x, y)
            return False
        if abs(x - self._place[0]) < 0.25 and abs(y - self._place[1]) < 0.2:
            self._moved_since = None
            return False
        self._moved_since = self._moved_since if self._moved_since is not None else now
        if now - self._moved_since < STEADY_S or now - self._moved_at < BETWEEN_MOVES_S:
            return False
        self._place, self._moved_since, self._moved_at = (x, y), None, now
        return True
