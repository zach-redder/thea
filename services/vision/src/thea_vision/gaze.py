"""Which monitor someone looks at, from the numbers of a face: where the head is, which way it points, and the eyes.

The place on the screens is where the line of sight meets them, and that's nearly linear in a few numbers that also
hold when he moves: how far the head is to the side, and its distance times the turn of head and eyes. So a few dozen
dots are enough to learn it, if he also moves a little while he looks at them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

Numbers = np.ndarray[Any, np.dtype[np.float64]]

BLINK = 0.5
AWAY = 0.35  # of a monitor's width past its edge, and he's looking at something else
AWAY_BELOW = 0.6  # of its height: up and down is measured worse
STIFF = 0.02  # keeps noise from being taken for a rule
FEWEST = 40
RIGHT_EYE, LEFT_EYE = (33, 133, 468), (362, 263, 473)  # outer and inner corner (by x), and the iris


@dataclass(frozen=True)
class Screen:
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class Look:
    """One picture of a face, in numbers. Centimeters from the camera, tangents, and halves of an eye's width."""

    x: float
    y: float
    distance: float
    turn: float
    tilt: float
    eye_x: float
    eye_y: float
    lids: float = 0.0  # how far they're down: 0 open, 1 closed


def look_of(points: Numbers, pose: Numbers, shapes: Mapping[str, float]) -> Look | None:
    """From MediaPipe's landmarks, pose matrix and blendshapes. None: he's blinking, or it isn't a usable face."""
    if min(shapes.get("eyeBlinkLeft", 0), shapes.get("eyeBlinkRight", 0)) > BLINK:
        return None
    ahead, at = pose[:3, 2], pose[:3, 3]
    if ahead[2] <= 0.2 or at[2] >= 0:
        return None
    across = []
    for one, other, iris in (RIGHT_EYE, LEFT_EYE):
        a, b = points[one, 0], points[other, 0]
        if abs(b - a) < 1e-6:
            return None
        across.append((points[iris, 0] - (a + b) / 2) / ((b - a) / 2))
    up = shapes.get("eyeLookUpLeft", 0) + shapes.get("eyeLookUpRight", 0)
    down = shapes.get("eyeLookDownLeft", 0) + shapes.get("eyeLookDownRight", 0)
    return Look(
        x=float(at[0]),
        y=float(at[1]),
        distance=float(-at[2]),
        turn=float(ahead[0] / ahead[2]),
        tilt=float(ahead[1] / ahead[2]),
        eye_x=float(sum(across) / 2),
        eye_y=float((up - down) / 2),
        lids=float(shapes.get("eyeBlinkLeft", 0) + shapes.get("eyeBlinkRight", 0)) / 2,
    )


def _across(look: Look) -> list[float]:
    return [look.x, look.distance * look.turn, look.distance * look.eye_x]


def _down(look: Look) -> list[float]:
    return [look.y, look.distance * look.tilt, look.distance * look.eye_y]


@dataclass(frozen=True)
class _Line:
    middle: Numbers
    spread: Numbers
    weights: Numbers
    base: float

    @classmethod
    def fit(cls, rows: Numbers, wanted: Numbers) -> _Line:
        middle, spread = rows.mean(axis=0), rows.std(axis=0) + 1e-9
        scaled, base = (rows - middle) / spread, float(wanted.mean())
        square = scaled.T @ scaled + STIFF * len(rows) * np.eye(rows.shape[1])
        return cls(middle, spread, np.linalg.solve(square, scaled.T @ (wanted - base)), base)

    def at(self, row: Sequence[float]) -> float:
        return float((np.asarray(row) - self.middle) / self.spread @ self.weights) + self.base


@dataclass(frozen=True)
class _Elsewhere:
    """Tells a look at the phone or the desk from one at the monitors. How far down is measured too badly for that: a
    phone in the hand is right below a monitor, but the head and the lids go down with it."""

    weights: Numbers
    edge: float

    @staticmethod
    def row(look: Look) -> list[float]:
        return [*_across(look), *_down(look), look.tilt, look.eye_y, look.lids]

    @classmethod
    def fit(cls, screens: Numbers, away: Numbers) -> _Elsewhere:
        spread = np.sqrt((screens.var(axis=0) + away.var(axis=0)) / 2) + 1e-9
        one, other = screens / spread, away / spread
        both = (np.cov(one, rowvar=False) + np.cov(other, rowvar=False)) / 2 + STIFF * np.eye(one.shape[1])
        weights = np.linalg.solve(both, other.mean(axis=0) - one.mean(axis=0))
        a, b = one @ weights, other @ weights
        # As many spreads from the one as from the other.
        edge = (a.mean() * b.std() + b.mean() * a.std()) / (a.std() + b.std() + 1e-9)
        return cls(weights / spread, float(edge))

    def says(self, looks: Sequence[Look]) -> bool:
        return float(np.median([np.asarray(self.row(k)) @ self.weights for k in looks])) > self.edge


class Gaze:
    def __init__(
        self, across: _Line, down: _Line, screens: Sequence[Screen], elsewhere: _Elsewhere | None = None
    ) -> None:
        self._elsewhere = elsewhere
        self._across = across
        self._down = down
        self.screens = list(screens)

    @classmethod
    def fit(
        cls,
        looks: Sequence[Look],
        points: Sequence[tuple[float, float]],
        screens: Sequence[Screen],
        away: Sequence[Look] = (),
    ) -> Gaze:
        """From looks at known places, and at what isn't a monitor."""
        if len(looks) < FEWEST or len(looks) != len(points):
            raise ValueError("That's too little to calibrate with. Was the face in the picture?")
        wanted = np.asarray(points, dtype=np.float64)
        return cls(
            _Line.fit(np.asarray([_across(k) for k in looks]), wanted[:, 0]),
            _Line.fit(np.asarray([_down(k) for k in looks]), wanted[:, 1]),
            screens,
            _Elsewhere.fit(
                np.asarray([_Elsewhere.row(k) for k in looks]), np.asarray([_Elsewhere.row(k) for k in away])
            )
            if len(away) >= FEWEST
            else None,
        )

    def at(self, looks: Sequence[Look]) -> tuple[float, float] | None:
        """The place on the desktop, from the last few pictures. The median, so one bad picture is nothing."""
        if not looks:
            return None
        return (
            float(np.median([self._across.at(_across(k)) for k in looks])),
            float(np.median([self._down.at(_down(k)) for k in looks])),
        )

    def screen(self, looks: Sequence[Look]) -> int | None:
        """The number of the monitor. None: none of them."""
        place = self.at(looks)
        if place is None or (self._elsewhere is not None and self._elsewhere.says(looks)):
            return None

        def past(s: Screen) -> tuple[float, float]:
            x, y = place
            return max(s.x - x, x - s.x - s.width, 0) / s.width, max(s.y - y, y - s.y - s.height, 0) / s.height

        best = min(range(len(self.screens)), key=lambda i: sum(past(self.screens[i])))
        across, down = past(self.screens[best])
        return best if across <= AWAY and down <= AWAY_BELOW else None
