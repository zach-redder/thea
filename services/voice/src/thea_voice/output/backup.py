"""A voice on this computer for when ElevenLabs can't speak: out of credits, offline, or down.

It sounds plainer than hers, but an assistant that goes silent for the rest of the month is worse.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

from thea_contracts import SPEECH_SAMPLE_RATE, Delivery
from thea_voice.output.tts import DELIVERIES, OutOfCredits, SpeechUnavailable

logger = logging.getLogger(__name__)

MODEL = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
FOLDER = Path(__file__).resolve().parents[3] / "models" / "speech" / MODEL
SPEAKER = 2  # the lowest and calmest of its women's voices
STEPS = 5  # 8 sounds barely better and takes half as long again
PACE = 1.05
LOUDEST = 0.7
SOFTER = 0.6
THREADS = 4
QUIET = 0.02  # of its loudest
BEFORE_S = 0.03
AFTER_S = 0.18  # the pause before her next sentence

# How long before ElevenLabs is asked to speak again. Out of credits, its balance says sooner that there are new ones:
# looking is free, but takes 0.2 s.
NO_CREDITS_S = 3600.0
LOOK_EVERY_S = 60.0
ENOUGH = 500  # fewer would be gone again within a reply or two
HICCUP_S = 30.0

Samples = npt.NDArray[np.float32]


class Mouth(Protocol):
    @property
    def name(self) -> str: ...

    def stream(
        self, text: str, voice: str, previous_text: str | None = None, delivery: Delivery | None = None
    ) -> AsyncIterator[bytes]: ...


class Hers(Mouth, Protocol):
    async def credits_left(self) -> int | None:
        """None when it won't say."""


def at_rate(sound: Samples, rate: int, wanted: int) -> Samples:
    """A whole sentence at another sample rate, without the ringing that skipping samples causes."""
    count = round(len(sound) * wanted / rate)
    return np.asarray(np.fft.irfft(np.fft.rfft(sound), count) * (count / len(sound)), dtype=np.float32)


def trimmed(sound: Samples, rate: int) -> Samples:
    """Without the silence around it: "mm-hm" comes with almost a second of it."""
    loud = np.flatnonzero(np.abs(sound) > QUIET * np.abs(sound).max())
    if not len(loud):
        return sound
    return sound[max(0, loud[0] - round(BEFORE_S * rate)) : loud[-1] + round(AFTER_S * rate)]


class LocalVoice:
    name = MODEL

    def __init__(self, folder: Path = FOLDER) -> None:
        self._folder = folder
        self._engine: Any = None
        self._one = threading.Lock()

    def warm_up(self) -> None:
        with self._one:
            self._load()

    def _load(self) -> Any:
        if self._engine is None:
            try:
                import sherpa_onnx
            except ImportError as err:
                raise SpeechUnavailable("The voice on this computer isn't installed.") from err
            if not (self._folder / "vocoder.int8.onnx").is_file():
                raise SpeechUnavailable("The voice on this computer isn't downloaded. Run `just voice-model`.")
            files = {
                part: str(self._folder / f"{part}.int8.onnx")
                for part in ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")
            }
            model = sherpa_onnx.OfflineTtsSupertonicModelConfig(
                **files,
                tts_json=str(self._folder / "tts.json"),
                unicode_indexer=str(self._folder / "unicode_indexer.bin"),
                voice_style=str(self._folder / "voice.bin"),
            )
            self._engine = sherpa_onnx.OfflineTts(
                sherpa_onnx.OfflineTtsConfig(
                    model=sherpa_onnx.OfflineTtsModelConfig(supertonic=model, num_threads=THREADS)
                )
            )
        return self._engine

    def _make(self, text: str, delivery: Delivery | None) -> bytes:
        with self._one:
            engine = self._load()
            import sherpa_onnx

            how = sherpa_onnx.GenerationConfig()
            how.sid, how.num_steps = SPEAKER, STEPS
            how.speed = PACE * (DELIVERIES[delivery][1] if delivery else 1.0)
            how.extra["lang"] = "en"
            made = engine.generate(text, how)
        sound = np.asarray(made.samples, dtype=np.float32)
        if not len(sound):
            raise SpeechUnavailable("The voice on this computer couldn't say that.")
        sound = at_rate(trimmed(sound, made.sample_rate), made.sample_rate, SPEECH_SAMPLE_RATE)
        level = LOUDEST * (SOFTER if delivery == "soft" else 1.0)
        sound *= level / max(float(np.abs(sound).max()), 1e-6)
        return (sound * 32767).astype("<i2").tobytes()

    async def stream(
        self, text: str, voice: str, previous_text: str | None = None, delivery: Delivery | None = None
    ) -> AsyncIterator[bytes]:
        yield await asyncio.to_thread(self._make, text, delivery)


class Backup:
    """Her own voice, or the local one while hers can't be had."""

    def __init__(self, hers: Hers, local: Mouth, clock: Callable[[], float] = time.monotonic) -> None:
        self._hers = hers
        self._local = local
        self._clock = clock
        self._until = 0.0
        self._why: SpeechUnavailable | None = None
        self._look_at = 0.0

    async def _new_credits(self) -> None:
        """Zach bought some, or the month began: her own voice comes back with the next thing she says."""
        now = self._clock()
        if not isinstance(self._why, OutOfCredits) or not self._look_at <= now < self._until:
            return
        self._look_at = now + LOOK_EVERY_S
        left = await self._hers.credits_left()
        if left is not None and left >= ENOUGH:
            logger.info("ElevenLabs has credits again.")
            self._until = now

    @property
    def name(self) -> str:
        return (self._local if self._why and self._clock() < self._until else self._hers).name

    async def stream(
        self, text: str, voice: str, previous_text: str | None = None, delivery: Delivery | None = None
    ) -> AsyncIterator[bytes]:
        await self._new_credits()
        if self._why is None or self._clock() >= self._until:
            began = False
            try:
                async for chunk in self._hers.stream(text, voice, previous_text, delivery):
                    began = True
                    yield chunk
                self._why = None
                return
            except SpeechUnavailable as err:
                self._why = err
                self._until = self._clock() + (NO_CREDITS_S if isinstance(err, OutOfCredits) else HICCUP_S)
                self._look_at = self._clock() + LOOK_EVERY_S
                logger.warning("%s Speaking with the voice on this computer.", err)
                if began:
                    raise  # half a sentence in one voice and half in another would be worse
        try:
            async for chunk in self._local.stream(text, voice, previous_text, delivery):
                yield chunk
        except SpeechUnavailable as err:
            logger.warning("%s", err)
            raise self._why from err
