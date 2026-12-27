"""Whose voice it is: Zach's, someone else's, or can't tell (ADR 0019).

A small model on this machine turns a few seconds of speech into numbers that are close together for one person.
Those of Zach, averaged over a short reading, are the only thing kept, in one file here. Speech can't be made
from them. The recording itself is never written down, and neither leaves this machine.

"Can't tell" is a real answer: short words and noise give nothing to go on. It counts as Zach only just after his
voice was recognized (pipeline.py). It tells voices apart; it isn't a lock. Nothing risky is approved by voice.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from importlib.util import find_spec
from pathlib import Path
from typing import Any, Literal

import numpy as np

from thea_contracts import VoicePrint
from thea_voice.buffer import Audio
from thea_voice.config import REPO_ROOT
from thea_voice.input.vad import SAMPLE_RATE

logger = logging.getLogger(__name__)

Who = Literal["owner", "likely", "other"]

MODEL = REPO_ROOT / "services/voice/models/speaker/wespeaker_en_voxceleb_resnet34_LM.onnx"
KEPT_IN = REPO_ROOT / "services/voice/data/voiceprint.json"

# Measured with 20 people from LibriSpeech, 2 s of speech: 0.4 misses 0.8% of the right person and accepts 0.8%
# of the others. Below 0.25 is somebody else: at 2 s the right person never scored under 0.4 but for 0.8%.
OWNER_FROM = 0.4
OTHER_BELOW = 0.25
# In between, a cold or a noisy room is likelier than a stranger, if no stranger has been heard (pipeline.py).
LIKELY_FROM = 0.32
OWNER_FROM_S, OTHER_FROM_S = 1.2, 2.4  # of recording, which has about a second of quiet around the words
LISTEN_S = 6.0  # more than this changes nothing and takes longer

NEEDED_S = 20.0
PIECE_S = 3.0
# How alike each piece has to be to most of the others. Of 19 people nobody's own reading had a piece under 0.56;
# with one to three pieces of somebody else mixed in, the oddest piece never got over 0.39.
SAME_FROM = 0.47
LEARN_WITHIN_S = 180.0

NO_MODEL = "The model that tells voices apart isn't on this computer yet. Run `just voice-model` there."
MIXED = "That sounded like more than one voice. Try again when it's quiet."
TOO_LONG = "I didn't hear enough to go on. Try again."


class Voices:
    """`learn` and `who` run on the thread that does the recognizing; the rest can be called from anywhere."""

    def __init__(
        self, path: Path = KEPT_IN, *, model: Path = MODEL, embed: Callable[[Audio], Audio] | None = None
    ) -> None:
        self._path = path
        self._model = model
        self._embed = embed or self._run_model
        self._available = embed is not None or (model.is_file() and find_spec("sherpa_onnx") is not None)
        self._extractor: Any = None
        self._lock = threading.Lock()
        self._owner = self._read()
        self._pieces: list[Audio] | None = None  # not None: learning
        self._until = 0.0
        self._problem: str | None = None

    @property
    def known(self) -> bool:
        return self._available and self._owner is not None

    @property
    def learning(self) -> bool:
        with self._lock:
            if self._pieces is not None and time.monotonic() > self._until:
                self._pieces, self._problem = None, TOO_LONG
            return self._pieces is not None

    def status(self) -> VoicePrint:
        learning = self.learning
        with self._lock:
            return VoicePrint(
                available=self._available,
                known=self.known,
                learning=learning,
                seconds=min(len(self._pieces or []) * PIECE_S, NEEDED_S),
                needed=NEEDED_S,
                problem=self._problem if self._available else NO_MODEL,
            )

    def warm_up(self) -> None:
        if self.known:
            self._embed(np.zeros(SAMPLE_RATE, dtype=np.float32))

    def start(self) -> bool:
        if not self._available:
            return False
        with self._lock:
            self._pieces, self._problem = [], None
            self._until = time.monotonic() + LEARN_WITHIN_S
        return True

    def cancel(self) -> None:
        with self._lock:
            self._pieces = self._problem = None

    def forget(self) -> None:
        with self._lock:
            self._pieces = self._problem = self._owner = None
            self._path.unlink(missing_ok=True)

    def learn(self, audio: Audio) -> bool:
        """More of the reading. True when that was enough and the voice is known now."""
        size = round(PIECE_S * SAMPLE_RATE)
        found = [self._numbers(audio[i : i + size]) for i in range(0, len(audio) - size + 1, size)]
        with self._lock:
            if self._pieces is None:  # cancelled meanwhile
                return False
            self._pieces += found
            if len(self._pieces) * PIECE_S < NEEDED_S:
                return False
            pieces, self._pieces = np.stack(self._pieces), None
            alike = pieces @ pieces.T
            np.fill_diagonal(alike, np.nan)
            if np.nanmedian(alike, axis=1).min() < SAME_FROM:
                self._problem = MIXED
                return False
            middle = _unit(pieces.mean(axis=0))
            self._write(middle)
            self._owner = middle
        logger.info("learned a voice")
        return True

    def who(self, audio: Audio) -> Who | None:
        owner, seconds = self._owner, len(audio) / SAMPLE_RATE
        if not self._available or owner is None or seconds < OWNER_FROM_S:
            return None
        alike = float(self._numbers(audio[: round(LISTEN_S * SAMPLE_RATE)]) @ owner)
        if alike >= OWNER_FROM:
            return "owner"
        if alike >= LIKELY_FROM:
            return "likely"
        return "other" if alike < OTHER_BELOW and seconds >= OTHER_FROM_S else None

    def _numbers(self, audio: Audio) -> Audio:
        return _unit(self._embed(audio))

    def _run_model(self, audio: Audio) -> Audio:
        if self._extractor is None:
            import sherpa_onnx

            self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
                sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                    model=str(self._model), num_threads=2, debug=False, provider="cpu"
                )
            )
        stream = self._extractor.create_stream()
        stream.accept_waveform(sample_rate=SAMPLE_RATE, waveform=audio)
        stream.input_finished()
        return np.array(self._extractor.compute(stream), dtype=np.float32)

    def _read(self) -> Audio | None:
        try:
            numbers = np.array(json.loads(self._path.read_text(encoding="utf-8"))["owner"], dtype=np.float32)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as err:
            logger.warning("the saved voice can't be read (%s)", type(err).__name__)
            return None
        return _unit(numbers) if numbers.ndim == 1 and numbers.size else None

    def _write(self, owner: Audio) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        half = self._path.with_suffix(".new")
        half.write_text(json.dumps({"owner": [round(float(x), 6) for x in owner]}), encoding="utf-8")
        os.replace(half, self._path)


def _unit(numbers: Audio) -> Audio:
    length = float(np.linalg.norm(numbers))
    return numbers / length if length else numbers
