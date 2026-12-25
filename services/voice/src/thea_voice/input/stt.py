"""faster-whisper speech-to-text, on this machine. Recordings stay in memory and are never written to disk."""

from __future__ import annotations

import io
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

logger = logging.getLogger(__name__)

MODEL_DIR = Path(__file__).resolve().parents[3] / "models" / "large-v3-turbo"
MODEL_NAME = "large-v3-turbo"
# Biases spelling towards her name, which Whisper otherwise hears as "Tia" or "Thea's".
HOTWORDS = "THEA"
# In a room the call itself matters most: with only her name as the hint, "Hey THEA" came out as "Hey dear".
ROOM_HOTWORDS = "Hey Thea"
# Whisper invents a "Thank you." for noise; it also reports how likely it is that nobody spoke.
SILENCE_PROBABILITY = 0.6


class HearingUnavailable(Exception):
    """Speech recognition isn't running. The message is safe to show."""


class UnreadableAudio(Exception):
    """The recording couldn't be decoded."""


class Ears(Protocol):
    def warm_up(self) -> None: ...

    def transcribe(self, audio: bytes) -> str: ...


def _expose_cuda() -> None:
    """Windows only finds the pip-installed CUDA libraries if their folders are on PATH."""
    if sys.platform != "win32":
        return
    nvidia = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    folders = [str(p) for p in nvidia.glob("*/bin")]
    os.environ["PATH"] = os.pathsep.join([*folders, os.environ.get("PATH", "")])


class Whisper:
    """Loads once, then transcribes one recording at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model: Any = None

    def warm_up(self) -> None:
        """Load the model and run it once: the first pass on a GPU is several seconds slower than the rest."""
        try:
            with self._lock:
                model = self._load()
                list(model.transcribe(np.zeros(16_000, dtype=np.float32), language="en")[0])
        except HearingUnavailable as err:
            logger.warning("can't hear: %s", err)

    def transcribe(self, audio: bytes) -> str:
        """A finished recording, in whatever container it came in."""
        return self._read(io.BytesIO(audio), trim=True, hint=HOTWORDS)

    def transcribe_samples(self, samples: npt.NDArray[np.float32]) -> str:
        """16 kHz mono samples that are already known to be speech."""
        return self._read(samples, trim=False, hint=ROOM_HOTWORDS)

    def _read(self, audio: Any, *, trim: bool, hint: str) -> str:
        with self._lock:
            model = self._load()
            try:
                segments, _ = model.transcribe(
                    audio,
                    language="en",
                    beam_size=1,
                    vad_filter=trim,
                    condition_on_previous_text=False,
                    hotwords=hint,
                )
                heard = [s.text.strip() for s in segments if s.no_speech_prob < SILENCE_PROBABILITY]
            except (ValueError, IndexError, OSError) as err:  # PyAV: not audio, or no audio track
                raise UnreadableAudio from err
        return " ".join(heard).strip()

    def _load(self) -> Any:
        if self._model is None:
            _expose_cuda()
            try:
                import ctranslate2
                from faster_whisper import WhisperModel
            except ImportError as err:
                raise HearingUnavailable("Speech recognition isn't installed on this computer.") from err
            gpu = ctranslate2.get_cuda_device_count() > 0
            source = str(MODEL_DIR) if MODEL_DIR.exists() else MODEL_NAME
            self._model = WhisperModel(
                source, device="cuda" if gpu else "cpu", compute_type="int8_float16" if gpu else "int8"
            )
            logger.info("speech recognition ready on %s", "the GPU" if gpu else "the CPU")
        return self._model
