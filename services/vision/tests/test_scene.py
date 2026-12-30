"""What the camera side makes of what it sees, without a camera: numbers in, labels out."""

import numpy as np
import pytest

from thea_vision.scene import ALONE_AFTER_S, LEFT_AFTER_S, STEADY_S, Scene, Thing, dressed, torso

HIM = Thing("person", 0.9, (200, 80, 420, 470))
BLUE, RED = (200, 60, 30), (30, 30, 200)  # BGR


def room(shirt: tuple[int, int, int] = BLUE) -> np.ndarray:
    frame = np.full((480, 640, 3), 90, np.uint8)
    left, top, right, bottom = HIM.box
    frame[top:bottom, left:right] = shirt
    return frame


class Watched:
    def __init__(self) -> None:
        self.scene, self.now = Scene(), 1000.0

    def see(self, *things: Thing, seconds: float = 1.0, shirt: tuple[int, int, int] = BLUE) -> list[str]:
        labels = []
        for _ in range(max(1, round(seconds * 2))):
            self.now += 0.5
            for event in self.scene.update(list(things), room(shirt), self.now):
                labels.append(":".join([event.label, *event.holding]))
        return labels


@pytest.fixture
def watched() -> Watched:
    return Watched()


def test_he_comes_and_goes(watched: Watched) -> None:
    assert watched.see(seconds=5) == []
    assert watched.see(HIM, seconds=2) == ["came"]
    assert watched.see(HIM, seconds=30) == []
    assert watched.see(seconds=LEFT_AFTER_S - 2) == [], "bending down isn't leaving"
    assert watched.see(seconds=4) == ["left"]
    assert watched.see(HIM, seconds=2) == ["came"]


def test_one_wrong_picture_is_nobody(watched: Watched) -> None:
    assert watched.see(HIM, seconds=0.5) == []
    assert watched.see(seconds=5) == []


def test_a_second_person_stops_every_picture_at_once(watched: Watched) -> None:
    watched.see(HIM, seconds=5)
    assert watched.scene.may_look(watched.now)
    maybe = Thing("person", 0.3, (10, 100, 120, 400))  # not even sure
    labels = watched.see(HIM, maybe, seconds=0.5)
    assert labels == [] and not watched.scene.may_look(watched.now)
    assert watched.see(HIM, maybe, seconds=2) == ["company"]
    assert watched.see(HIM, seconds=ALONE_AFTER_S - 5) == [] and not watched.scene.may_look(watched.now)
    assert watched.see(HIM, seconds=10) == ["alone"] and watched.scene.may_look(watched.now)


def test_company_is_over_when_nobody_is_there(watched: Watched) -> None:
    other = Thing("person", 0.8, (10, 100, 120, 400))
    watched.see(HIM, other, seconds=5)
    assert "alone" in watched.see(seconds=ALONE_AFTER_S + 5)
    assert not watched.scene.may_look(watched.now), "nobody to look at"


def test_a_figure_on_a_shelf_is_no_visitor(watched: Watched) -> None:
    watched.see(HIM, Thing("person", 0.5, (10, 10, 25, 40)), seconds=5)
    assert watched.scene.may_look(watched.now)


def test_what_he_picks_up_is_news_once(watched: Watched) -> None:
    watched.see(HIM, seconds=5)
    bag = Thing("backpack", 0.7, (380, 200, 460, 330))
    assert watched.see(HIM, bag, seconds=3) == ["holding:backpack"]
    assert watched.see(HIM, bag, seconds=30) == []
    assert watched.see(HIM, seconds=30) == []
    assert watched.see(HIM, bag, seconds=3) == [], "put down and picked up again"
    assert watched.scene.holding == ["backpack"]


def test_what_stands_elsewhere_isnt_his(watched: Watched) -> None:
    watched.see(HIM, seconds=5)
    assert watched.see(HIM, Thing("suitcase", 0.9, (560, 300, 630, 470)), seconds=5) == []
    assert watched.see(HIM, Thing("laptop", 0.9, (300, 300, 380, 370)), seconds=5) == []


def test_other_clothes_are_news_once_hes_done_changing(watched: Watched) -> None:
    watched.see(HIM, seconds=5)
    assert watched.see(HIM, seconds=STEADY_S - 3, shirt=RED) == []
    assert watched.see(HIM, seconds=6, shirt=RED) == ["changed"]
    assert watched.see(HIM, seconds=60, shirt=RED) == []


def test_getting_up_is_news(watched: Watched) -> None:
    watched.see(HIM, seconds=40)
    up = Thing("person", 0.9, (420, 10, 620, 470))
    assert watched.see(up, seconds=STEADY_S + 3) in (["moved"], ["moved", "changed"], ["changed", "moved"])


def test_nobody_is_looked_at_undressed() -> None:
    skin = (120, 150, 205)
    assert dressed(torso(room(BLUE), HIM.box))
    assert not dressed(torso(room(skin), HIM.box))
