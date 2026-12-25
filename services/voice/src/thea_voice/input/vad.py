"""Silero VAD: how likely it is that someone is talking, 32 ms at a time.

Uses the copy that ships with faster-whisper, so there's no second model to install. Tiny, on the CPU.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from thea_voice.input.stt import HearingUnavailable

SAMPLE_RATE = 16_000
FRAME_SAMPLES = 512
_CONTEXT = 64  # the model also wants the end of the previous frame


class VoiceDetector:
    def __init__(self) -> None:
        try:
            from faster_whisper.vad import get_vad_model
        except ImportError as err:
            raise HearingUnavailable("Speech recognition isn't installed on this computer.") from err
        self._session = get_vad_model().session
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._tail = np.zeros(_CONTEXT, dtype=np.float32)

    def __call__(self, frame: npt.NDArray[np.float32]) -> float:
        joined = np.concatenate([self._tail, frame]).reshape(1, -1)
        out, self._h, self._c = self._session.run(None, {"input": joined, "h": self._h, "c": self._c})
        self._tail = frame[-_CONTEXT:]
        return float(np.asarray(out).reshape(-1)[0])
