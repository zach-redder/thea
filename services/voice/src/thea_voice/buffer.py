"""One utterance at a time, in memory only: finds where talking starts and stops, and keeps that audio.

A few hundred milliseconds from before the first word are kept, so it isn't clipped. Nothing is
persisted, ever.
"""

from __future__ import annotations

from collections import deque
from typing import Literal

import numpy as np
import numpy.typing as npt

Audio = npt.NDArray[np.float32]
Event = Literal["start", "pause", "resume", "end"]

SPEECH, SILENCE = 0.5, 0.35  # the model's own confidence; the gap between them stops it flickering
BEFORE_S = 0.4
START_S = 0.16  # shorter is a cough or a click
PAUSE_S = 0.25
END_S = 0.9  # until the words are known; then sentence.patience() says how long
LONGEST_S = 20.0


class Utterance:
    def __init__(self, frame_s: float) -> None:
        self._need_start = round(START_S / frame_s)
        self._need_pause = round(PAUSE_S / frame_s)
        self._frame_s = frame_s
        self.patience_s = END_S  # quiet that ends it; whoever knows the words may change it meanwhile
        self._longest = round(LONGEST_S / frame_s)
        self._before: deque[Audio] = deque(maxlen=round((BEFORE_S + START_S) / frame_s))
        self._frames: list[Audio] = []
        self._loud = self._quiet = 0
        self.talking = False

    @property
    def length_s(self) -> float:
        return len(self._frames) * self._frame_s if self.talking else 0.0

    @property
    def quiet_s(self) -> float:
        """How long it has been quiet at the end of it."""
        return self._quiet * self._frame_s

    def audio(self) -> Audio:
        return np.concatenate(self._frames)

    def push(self, frame: Audio, speech: float) -> Event | None:
        if not self.talking:
            self._before.append(frame)
            self._loud = self._loud + 1 if speech >= SPEECH else 0
            if self._loud < self._need_start:
                return None
            self.talking, self._quiet, self.patience_s = True, 0, END_S
            self._frames = list(self._before)
            self._before.clear()
            return "start"
        self._frames.append(frame)
        if len(self._frames) >= self._longest:
            return self._end()
        if speech >= SPEECH or (speech >= SILENCE and self._quiet == 0):
            resumed = self._quiet >= self._need_pause
            self._quiet = 0
            return "resume" if resumed else None
        self._quiet += 1
        if self._quiet >= max(round(self.patience_s / self._frame_s), self._need_pause + 1):
            return self._end()
        return "pause" if self._quiet == self._need_pause else None

    def _end(self) -> Event:
        self.talking, self._loud = False, 0
        return "end"
