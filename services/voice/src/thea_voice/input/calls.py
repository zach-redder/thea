"""Whether Zach is probably talking to someone else: another program has the microphone (a call, a game's voice chat).

Windows keeps, for every program, when it last began and stopped using the microphone. Nothing of what's said there
is touched. A program that crashed looks as if it never stopped, so it also has to be running.
"""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass

logger = logging.getLogger(__name__)

KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
OURS = {"python.exe", "pythonw.exe", "msedgewebview2.exe"}  # she herself, and the app's own microphone button
ALWAYS_S = 8 * 3600.0  # held for longer than any call: a program that improves the sound, not a talk
LOOK_S = 4.0
_EPOCH = 116_444_736_000_000_000  # Windows counts from 1601, in tenths of a microsecond


@dataclass(frozen=True)
class Use:
    program: str  # its path with # for \\, or the name of its package
    started: float  # seconds since 1970
    stopped: float  # 0: not yet


def _seconds(ticks: int) -> float:
    return (ticks - _EPOCH) / 1e7 if ticks else 0.0


def in_use(uses: Iterable[Use], now: float) -> list[str]:
    return [
        u.program
        for u in uses
        if not u.stopped and now - u.started < ALWAYS_S and u.program.rsplit("#", 1)[-1].lower() not in OURS
    ]


def called(program: str) -> str:
    """What to call it on a screen."""
    if "#" in program:
        return program.rsplit("#", 1)[-1].rsplit(".", 1)[0]
    return program.split("_")[0].rsplit(".", 1)[-1]


def on_a_call(uses: Iterable[Use], now: float, running: Callable[[str], bool] = lambda program: True) -> bool:
    return any(running(program) for program in in_use(uses, now))


def is_running(program: str) -> bool:
    import psutil

    path = program.replace("#", "\\").lower()
    package = f"\\windowsapps\\{path.split('_')[0]}_"
    for process in psutil.process_iter(["exe"]):
        exe = str(process.info["exe"] or "").lower()
        if exe == path or ("\\" not in path and package in exe):
            return True
    return False


def _read() -> list[Use]:
    if sys.platform != "win32":
        return []
    import winreg

    found: list[Use] = []

    def look(where: str) -> None:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, where) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                name = winreg.EnumKey(key, i)
                if name == "NonPackaged":
                    look(rf"{where}\{name}")
                    continue
                with winreg.OpenKey(key, name) as program:
                    try:
                        started = int(winreg.QueryValueEx(program, "LastUsedTimeStart")[0])
                        stopped = int(winreg.QueryValueEx(program, "LastUsedTimeStop")[0])
                    except OSError:  # allowed to, but never did
                        continue
                    found.append(Use(name, _seconds(started), _seconds(stopped)))

    look(KEY)
    return found


class Calls:
    """Asked every couple of seconds; looks a little less often."""

    def __init__(self) -> None:
        self._looked = 0.0
        self._on: str | None = None

    def now(self) -> str | None:
        """The program that has the microphone."""
        if time.monotonic() - self._looked >= LOOK_S or not self._looked:
            self._looked = time.monotonic()
            try:
                using = (called(p) for p in in_use(_read(), time.time()) if is_running(p))
                self._on = next(using, None)
            except Exception as err:  # without it she only listens as if nobody was calling
                logger.warning("couldn't see who uses the microphone (%s)", type(err).__name__)
                self._on = None
        return self._on
