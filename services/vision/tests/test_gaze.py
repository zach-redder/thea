"""Which monitor he looks at, on a made-up person in front of Zach's two monitors. No camera, no real face."""

import math

import numpy as np
import pytest

from thea_vision.gaze import Gaze, Look, Numbers, Screen, look_of

LEFT, RIGHT = Screen(0, 0, 2560, 1440), Screen(2560, 174, 1920, 1080)
CM = 42.0  # pixels in one, about, on both


class Person:
    """Turns the head part of the way and the eyes the rest. The camera sits on top of the left monitor."""

    def __init__(self, seed: int = 1) -> None:
        self.noise = np.random.default_rng(seed)
        self.x, self.y, self.distance, self.head = 4.0, -6.0, 65.0, 0.6

    def looks_at(self, px: float, py: float) -> Look:
        across = math.atan2((px - 1280) / CM - self.x, self.distance)
        down = math.atan2(-py / CM - self.y, self.distance)
        n = self.noise.normal
        return Look(
            x=self.x + n(0, 0.2),
            y=self.y + n(0, 0.2),
            distance=self.distance + n(0, 0.5),
            turn=math.tan(across * self.head) + n(0, 0.02),
            tilt=math.tan(down * self.head) + n(0, 0.02),
            eye_x=across * (1 - self.head) * 1.4 + n(0, 0.04),
            eye_y=down * (1 - self.head) * 1.4 + n(0, 0.06),
            lids=0.1 - 0.4 * down + n(0, 0.05),
        )


def dots(screen: Screen) -> list[tuple[float, float]]:
    return [
        (screen.x + fx * screen.width, screen.y + fy * screen.height) for fx in (0.1, 0.5, 0.9) for fy in (0.15, 0.85)
    ]


PHONE = [(px, py) for px in (900, 1280, 1900) for py in (2050, 2500, 3200)]  # in the hand, right below the monitors


def calibrated(person: Person, *, away: bool = False) -> Gaze:
    """As usual, and then moved a little to either side: without that nobody can tell what moving does."""
    looks, places = [], []
    x, distance = person.x, person.distance
    for aside, back in ((0, 0), (-6, 6), (6, -6)):
        person.x, person.distance = x + aside, distance + back
        for point in (p for s in (LEFT, RIGHT) for p in dots(s) for _ in range(15)):
            looks.append(person.looks_at(*point))
            places.append(point)
    person.x, person.distance = x, distance
    elsewhere = [person.looks_at(*p) for p in PHONE for _ in range(15)] if away else []
    return Gaze.fit(looks, places, [LEFT, RIGHT], elsewhere)


def right(gaze: Gaze, person: Person) -> float:
    asked = [(i, p) for i, s in enumerate((LEFT, RIGHT)) for p in dots(s) for _ in range(5)]
    return sum(gaze.screen([person.looks_at(*p) for _ in range(10)]) == i for i, p in asked) / len(asked)


def test_the_monitor_is_right_after_calibration() -> None:
    person = Person()
    assert right(calibrated(person), person) >= 0.95


@pytest.mark.parametrize(("x", "distance"), [(-6.0, 65.0), (12.0, 65.0), (4.0, 80.0), (4.0, 52.0)])
def test_it_stays_right_when_he_shifts_in_his_seat(x: float, distance: float) -> None:
    person = Person()
    gaze = calibrated(person)
    person.x, person.distance = x, distance
    assert right(gaze, person) >= 0.95


def test_looking_at_the_desk_or_the_wall_is_no_monitor() -> None:
    person = Person()
    gaze = calibrated(person)
    for away in ((1280, 4200), (-3500, 700), (8500, 700)):
        assert gaze.screen([person.looks_at(*away) for _ in range(10)]) is None
    assert gaze.screen([]) is None  # no face at all


@pytest.mark.parametrize(("x", "distance"), [(4.0, 65.0), (-4.0, 65.0), (10.0, 72.0), (4.0, 55.0)])
def test_a_phone_right_below_the_monitor_can_be_taught(x: float, distance: float) -> None:
    person = Person()
    gaze = calibrated(person, away=True)
    person.x, person.distance = x, distance
    seen = [gaze.screen([person.looks_at(*p) for _ in range(10)]) for p in PHONE for _ in range(5)]
    assert seen.count(None) / len(seen) >= 0.95
    assert right(gaze, person) >= 0.95  # and the monitors are still the monitors


def test_too_little_to_go_by_is_said() -> None:
    with pytest.raises(ValueError, match="calibrat"):
        Gaze.fit([Person().looks_at(0, 0)], [(0, 0)], [LEFT, RIGHT])


def test_reading_a_face() -> None:
    """Straight ahead, 60 cm away, eyes in the middle. Then the head turned, and then the eyes."""
    points: Numbers = np.zeros((478, 3))
    for corner, x in ((33, 0.40), (133, 0.44), (362, 0.56), (263, 0.60)):
        points[corner, 0] = x
    points[468, 0], points[473, 0] = 0.42, 0.58
    pose: Numbers = np.eye(4)
    pose[2, 3] = -60
    ahead = look_of(points, pose, {})
    assert ahead is not None and ahead.distance == 60
    assert (ahead.turn, ahead.tilt, ahead.eye_x, ahead.eye_y) == pytest.approx((0, 0, 0, 0))
    a = math.radians(20)
    pose[:3, :3] = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    turned = look_of(points, pose, {})
    assert turned is not None and turned.turn == pytest.approx(math.tan(a))
    points[468, 0] += 0.01
    points[473, 0] += 0.01
    aside = look_of(points, pose, {})
    assert aside is not None and aside.eye_x == pytest.approx(0.5)
    assert look_of(points, pose, {"eyeBlinkLeft": 0.8, "eyeBlinkRight": 0.9}) is None
