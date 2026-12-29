"""Tests whether the webcam can tell which monitor you look at (docs/focus.md). About four minutes:

    uv run --no-sync --with mediapipe==0.10.21 python services/vision/scripts/try_gaze.py

Look at each dot until the next one comes. Space goes on, Esc stops. Pictures are looked at in memory and forgotten;
nothing is saved or sent. At the end it says how often it was right, on the screen and in the terminal.

Keep that version: MediaPipe 1.x for Python reports its use to Google and can't be told not to.
"""

from __future__ import annotations

import ctypes
import hashlib
import random
import sys
import threading
import time
import tkinter as tk
import urllib.request
from collections import deque
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from thea_vision.camera import CameraGone, Webcam
from thea_vision.config import get_settings
from thea_vision.gaze import Gaze, Look, Screen, look_of

MODEL = Path(__file__).parents[1] / "models" / "face_landmarker.task"
URL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"

SETTLE_S = 0.8  # the eyes need a moment to get there
STAY_S = 1.0
TEST_S = 2.0
WINDOW_S = 0.5  # what one answer is made from
AWAY_S = 10.0
WANTED = 0.95
LEND_AGAIN_S = 15.0
BACK, INK, DIM, DOT = "#050b14", "#d6ecff", "#6f8ba6", "#38bdf8"

Taken = tuple[float, Look | None]  # when, and what; None: no usable face


@dataclass
class Round:
    title: str
    text: str
    teaches: bool  # otherwise it's a test
    per_screen: int
    away: bool = False
    asked: int = 0
    right: int = 0
    answers: list[bool] = field(default_factory=list)  # one for every half second
    faceless: int = 0
    pictures: int = 0
    seconds: float = 0
    misses: list[str] = field(default_factory=list)


def rounds() -> list[Round]:
    return [
        Round("Look at each dot", "Sit as you usually do. Move your head as you normally would.", True, 6),
        Round("Now move to the left", "Lean or slide a bit to the left, and a bit back. Stay there.", True, 4),
        Round("Now to the right", "A bit to the right, and a bit closer. Stay there.", True, 4),
        Round(
            "Now look away",
            "Phone in hand, keyboard, desk: a few seconds each, until it beeps.",
            True,
            0,
            away=True,
        ),
        Round("Test: as usual", "Sit as you usually do again.", False, 10),
        Round("Test: moved", "Sit differently: slouch, lean, turn the chair a little. However you like.", False, 10),
        Round("Test: looking away", "Phone, keyboard or desk again, until it beeps.", False, 0, away=True),
    ]


class Eyes(threading.Thread):
    """Turns the camera's pictures into numbers, one at a time."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.seen: deque[Taken] = deque(maxlen=600)
        self.wrong: str | None = None
        self.stopping = threading.Event()

    def run(self) -> None:
        import cv2
        import mediapipe as mp

        vision = mp.tasks.vision
        options = vision.FaceLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_buffer=MODEL.read_bytes()),
            running_mode=vision.RunningMode.VIDEO,
            output_face_blendshapes=True,
            output_facial_transformation_matrixes=True,
        )
        camera = Webcam(get_settings().camera_index, steady=True)
        try:
            for attempt in range(5):  # her eyes may need a moment to let go of it
                try:
                    camera.start()
                    break
                except CameraGone:
                    if attempt == 4:
                        raise
                    time.sleep(1)
            with vision.FaceLandmarker.create_from_options(options) as finder:
                began = time.monotonic()
                while not self.stopping.is_set():
                    frame = camera.read()
                    now = time.monotonic()
                    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                    self.seen.append((now, numbers(finder.detect_for_video(image, int((now - began) * 1000)))))
        except Exception as err:
            self.wrong = str(err) if isinstance(err, CameraGone) else f"{type(err).__name__}: {err}"
        finally:
            camera.stop()


def numbers(result: object) -> Look | None:
    import numpy as np

    faces = result.face_landmarks  # type: ignore[attr-defined]
    if not faces:
        return None
    points = np.array([(p.x, p.y, p.z) for p in faces[0]])
    shapes = {s.category_name: s.score for s in result.face_blendshapes[0]}  # type: ignore[attr-defined]
    return look_of(points, np.asarray(result.facial_transformation_matrixes[0]), shapes)  # type: ignore[attr-defined]


class Trial:
    def __init__(self, screens: list[Screen], seen: deque[Taken], wrong: Callable[[], str | None]) -> None:
        self.screens = screens
        self.seen = seen
        self.wrong = wrong
        self.rounds = rounds()
        self.at = -1
        self.dots: list[tuple[int, float, float]] = []
        self.looks: list[Look] = []
        self.places: list[tuple[float, float]] = []
        self.away: list[Look] = []
        self.gaze: Gaze | None = None
        self.waiting = True
        self.root = tk.Tk()
        self.root.withdraw()
        self.boards = []
        for s in screens:
            window = tk.Toplevel(self.root, bg=BACK)
            window.overrideredirect(True)
            window.geometry(f"{s.width}x{s.height}+{s.x}+{s.y}")
            window.attributes("-topmost", True)
            board = tk.Canvas(window, bg=BACK, highlightthickness=0)
            board.pack(fill="both", expand=True)
            window.bind("<Escape>", lambda _: self.root.destroy())
            window.bind("<space>", lambda _: self.go())
            window.bind("<Button-1>", lambda _: self.go())
            self.boards.append(board)
        self.boards[0].focus_force()
        self.next_round()

    def say(self, title: str, *lines: str) -> None:
        for s, board in zip(self.screens, self.boards, strict=True):
            board.delete("all")
            board.create_text(s.width / 2, s.height / 2 - 60, text=title, fill=INK, font=("Segoe UI", 30))
            text, font, middle = "\n".join(lines), ("Segoe UI", 16), (s.width / 2, s.height / 2 + 20)
            board.create_text(middle, text=text, fill=DIM, font=font, justify="center", anchor="n")

    def next_round(self) -> None:
        self.at += 1
        self.waiting = True
        if self.at == len(self.rounds):
            self.finish()
            return
        if self.gaze is None and not self.rounds[self.at].teaches:
            try:
                self.gaze = Gaze.fit(self.looks, self.places, self.screens, self.away)
            except ValueError as err:
                self.at = len(self.rounds)
                self.say("That didn't work", str(err), "Esc closes this.")
                print(err)
                return
        now = self.rounds[self.at]
        self.say(now.title, now.text, "", "Space to go on")

    def go(self) -> None:
        if not self.waiting:
            return
        if self.at >= len(self.rounds):
            self.root.destroy()
            return
        if self.wrong():
            self.say("The camera isn't working", str(self.wrong()), "Esc closes this.")
            return
        if not self.seen:
            self.say("The camera is starting", "Press space again in a moment.")
            return
        self.waiting = False
        now = self.rounds[self.at]
        if now.away:
            self.say("Look away now", now.text)
            self.root.after(int(SETTLE_S * 2000), lambda: self.collect(None, time.monotonic(), AWAY_S))
            return
        self.dots = []
        for i in range(len(self.screens)):
            across = [0.08, 0.5, 0.92] * 4
            for n in range(now.per_screen):
                high = (0.1, 0.9)[n % 2] if n != 1 else 0.5
                fx, fy = (at + random.uniform(-0.04, 0.04) for at in (across[n], high))  # noqa: S311 -- just a place
                self.dots.append((i, fx, fy))
        random.shuffle(self.dots)
        self.next_dot()

    def next_dot(self) -> None:
        for board in self.boards:
            board.delete("all")
        if not self.dots:
            self.next_round()
            return
        i, fx, fy = self.dots.pop()
        s, stay = self.screens[i], STAY_S if self.rounds[self.at].teaches else TEST_S
        x, y = fx * s.width, fy * s.height
        for r, color in ((22, "#0e3a5a"), (9, DOT), (2, BACK)):
            self.boards[i].create_oval(x - r, y - r, x + r, y + r, fill=color, outline="")
        self.root.after(int(SETTLE_S * 1000), lambda: self.collect((i, s.x + x, s.y + y), time.monotonic(), stay))

    def collect(self, dot: tuple[int, float, float] | None, since: float, for_s: float) -> None:
        self.root.after(int(for_s * 1000), lambda: self.take(dot, since))

    def take(self, dot: tuple[int, float, float] | None, since: float) -> None:
        now = self.rounds[self.at]
        got = [(t, look) for t, look in list(self.seen) if t >= since]
        looks = [look for _, look in got if look is not None]
        now.pictures += len(got)
        now.seconds += time.monotonic() - since
        now.faceless += len(got) - len(looks)
        if now.teaches and dot is not None:
            self.looks += looks
            self.places += [dot[1:]] * len(looks)
        elif now.teaches:
            self.away += looks
        elif self.gaze is not None:
            wanted = None if dot is None else dot[0]
            now.asked += 1
            now.right += self.gaze.screen(looks) == wanted
            if self.gaze.screen(looks) != wanted:
                now.misses.append(self.miss(dot, looks))
            start = since
            while got and start + WINDOW_S <= got[-1][0]:
                some = [k for t, k in got if k is not None and start <= t < start + WINDOW_S]
                now.answers.append(self.gaze.screen(some) == wanted)
                start += WINDOW_S
        if now.away:
            self.root.bell()
            self.next_round()
        else:
            self.next_dot()

    def miss(self, dot: tuple[int, float, float] | None, looks: list[Look]) -> str:
        """Where he was thought to look, for finding out why. Pixels on the desktop, nothing about the face."""
        place = self.gaze.at(looks) if self.gaze is not None else None
        thought = "nowhere" if place is None else f"{place[0]:.0f},{place[1]:.0f}"
        said = self.gaze.screen(looks) if self.gaze is not None else None
        real = "away" if dot is None else f"{dot[1]:.0f},{dot[2]:.0f}"
        return f"  missed: {real}, seen at {thought} ({'away' if said is None else f'monitor {said + 1}'})"

    def finish(self) -> None:
        lines, good = [], True
        for r in (r for r in self.rounds if not r.teaches):
            share = sum(r.answers) / max(len(r.answers), 1)
            good = good and share >= WANTED
            dots = "" if r.away else f"{r.right} of {r.asked} dots, "
            lines.append(f"{r.title.removeprefix('Test: ')}: {dots}{share:.0%} of the half seconds")
        pictures = sum(r.pictures for r in self.rounds)
        blind = sum(r.faceless for r in self.rounds) / max(pictures, 1)
        speed = pictures / max(sum(r.seconds for r in self.rounds), 0.1)
        lines.append(f"{pictures} pictures, {speed:.0f} a second, {blind:.0%} without a usable face")
        title = "Good enough to use" if good else "Not good enough yet"
        print(title, *lines, *(m for r in self.rounds for m in r.misses), sep="\n")
        self.say(title, *lines, "", "Space closes this")


def monitors() -> list[Screen]:
    found: list[Screen] = []

    def each(_m: int, _dc: int, rect: ctypes._Pointer[wintypes.RECT], _data: int) -> int:
        r = rect.contents
        found.append(Screen(r.left, r.top, r.right - r.left, r.bottom - r.top))
        return 1

    kind = ctypes.WINFUNCTYPE(
        ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )
    ctypes.windll.user32.EnumDisplayMonitors(None, None, kind(each), 0)
    return sorted(found, key=lambda s: s.x)


def get_model() -> None:
    if MODEL.is_file() and hashlib.sha256(MODEL.read_bytes()).hexdigest() == SHA256:
        return
    with urllib.request.urlopen(URL, timeout=60) as response:  # noqa: S310 -- a fixed https address
        data = response.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit("What came back isn't the model that was tested. Nothing was saved.")
    MODEL.write_bytes(data)


def borrow(done: threading.Event) -> None:
    """Her eyes let go of the camera for as long as this runs (ADR 0035). Without her there's nobody to ask."""
    settings = get_settings()
    token = settings.thea_api_token
    headers = {"Authorization": f"Bearer {token.get_secret_value()}"} if token else {}

    def ask(on: bool) -> None:
        try:
            httpx.post(f"{settings.agent_url}/api/v1/eyes/hands", json={"on": on}, headers=headers, timeout=5)
        except httpx.HTTPError:
            pass

    ask(True)
    while not done.wait(LEND_AGAIN_S):
        ask(True)
    ask(False)


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("This test is for Windows.")
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels, whatever each monitor's scaling
    screens = monitors()
    if len(screens) < 2:
        raise SystemExit("There's only one monitor.")
    get_model()
    done = threading.Event()
    lending = threading.Thread(target=borrow, args=(done,))
    lending.start()
    eyes = Eyes()
    eyes.start()
    try:
        Trial(screens, eyes.seen, lambda: eyes.wrong).root.mainloop()
    finally:
        eyes.stopping.set()
        eyes.join(5)
        done.set()
        lending.join(6)


if __name__ == "__main__":
    main()
