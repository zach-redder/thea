"""What this PC is playing (the others in a call, a video), as text, only while a transcript runs.

Windows hands out a copy of what goes to the speakers (WASAPI loopback). It stays in memory, is turned into
words on this machine, and is gone. Her own voice is left out.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any, Protocol

import numpy as np

from thea_voice.buffer import Audio, Utterance
from thea_voice.input.relevance_filter import echoes
from thea_voice.input.vad import FRAME_SAMPLES, SAMPLE_RATE, VoiceDetector

logger = logging.getLogger(__name__)

FRAME_S = FRAME_SAMPLES / SAMPLE_RATE
WAIT_S = 0.1  # Windows sends nothing while nothing plays, so silence is noticed by waiting this long
MAX_WAITING = 100  # blocks of about 0.1 s, if this computer is too busy to keep up
_TAPS = 63  # of the filter that keeps high sounds from turning into noise at the lower rate

_SILENCE: Audio = np.zeros(FRAME_SAMPLES, dtype=np.float32)


class Resampler:
    """Any rate and channel count to 16 kHz mono, block by block without seams."""

    def __init__(self, rate: int, channels: int) -> None:
        self._channels = channels
        self._step = rate / SAMPLE_RATE
        cutoff = min(1.0, 0.9 / self._step)
        at = np.arange(_TAPS) - (_TAPS - 1) / 2
        shape = np.sinc(at * cutoff) * np.hamming(_TAPS)
        self._filter = shape / shape.sum()
        self._tail = np.zeros(_TAPS - 1)
        self._last = np.zeros(1)
        self._at = 1.0  # where the next sample falls, counted from self._last

    def __call__(self, pcm: bytes) -> Audio:
        mono = np.frombuffer(pcm, dtype="<i2").reshape(-1, self._channels).mean(axis=1) / 32768
        if not len(mono):
            return np.zeros(0, dtype=np.float32)
        joined = np.concatenate([self._tail, mono])
        self._tail = joined[-(_TAPS - 1) :]
        smooth = np.concatenate([self._last, np.convolve(joined, self._filter, "valid")])
        end = len(smooth) - 1
        wanted = np.arange(self._at, end + 1e-9, self._step)
        if len(wanted):
            self._at = float(wanted[-1]) + self._step
        self._at -= end
        self._last = smooth[-1:]
        out: Audio = np.interp(wanted, np.arange(len(smooth)), smooth).astype(np.float32)
        return out


class SoundReader:
    """Frames in, sentences out. Fed from one thread; transcribing runs elsewhere (`submit`)."""

    def __init__(
        self,
        *,
        detect: Callable[[Audio], float],
        transcribe: Callable[[Audio], str],
        submit: Callable[[Callable[[], str]], Future[str]],
        note: Callable[[str], None],
        her_words: Callable[[], str],
    ) -> None:
        self._detect = detect
        self._transcribe = transcribe
        self._submit = submit
        self._note = note
        self._her_words = her_words
        self._speech = Utterance(FRAME_S)

    def feed(self, frame: Audio) -> None:
        self._push(frame, self._detect(frame))

    def nothing(self, seconds: float) -> None:
        if self._speech.talking:
            for _ in range(round(seconds / FRAME_S)):
                self._push(_SILENCE, 0.0)

    def _push(self, frame: Audio, speech: float) -> None:
        if self._speech.push(frame, speech) != "end":
            return
        audio, hers = self._speech.audio(), self._her_words()
        self._submit(lambda: self._transcribe(audio)).add_done_callback(lambda done: self._write(done, hers))

    def _write(self, done: Future[str], hers: str) -> None:
        if done.cancelled():
            return
        if (err := done.exception()) is not None:
            logger.warning("couldn't transcribe the PC's sound (%s)", type(err).__name__)
            return
        words = done.result().strip()
        if words and not echoes(words, hers):
            self._note(words)


class Sound(Protocol):
    def start(self) -> None: ...

    def close(self) -> None: ...

    def moved(self) -> bool: ...  # the sound goes somewhere else now (headphones plugged in)


class ComputerSound:
    """The default output device, listened to. Blocking; Windows only."""

    def __init__(self, reader: Callable[[VoiceDetector], SoundReader]) -> None:
        self._make_reader = reader
        self._audio: Any = None
        self._stream: Any = None
        self._device = ""
        self._blocks: queue.Queue[bytes | None] = queue.Queue(MAX_WAITING)
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        import pyaudiowpatch as pa

        reader = self._make_reader(VoiceDetector())
        self._audio = pa.PyAudio()
        device = self._audio.get_default_wasapi_loopback()
        rate, channels = int(device["defaultSampleRate"]), int(device["maxInputChannels"])
        blocks: queue.Queue[bytes | None] = queue.Queue(MAX_WAITING)

        def callback(data: bytes, count: int, when: Any, status: int) -> tuple[bytes, int]:
            try:
                blocks.put_nowait(data)
            except queue.Full:
                pass
            return data, pa.paContinue

        self._blocks, self._device = blocks, str(device["name"])
        self._stream = self._audio.open(
            format=pa.paInt16,
            channels=channels,
            rate=rate,
            frames_per_buffer=rate // 10,
            input=True,
            input_device_index=device["index"],
            stream_callback=callback,
        )
        convert = Resampler(rate, channels)
        self._thread = threading.Thread(target=_read, args=(blocks, convert, reader), name="computer", daemon=True)
        self._thread.start()
        logger.info("writing down what this PC plays")

    def close(self) -> None:
        stream, self._stream = self._stream, None
        audio, self._audio = self._audio, None
        if stream is not None:
            stream.close()
        if audio is not None:
            audio.terminate()
        thread, self._thread = self._thread, None
        if thread is not None:
            try:
                self._blocks.put(None, timeout=1)
            except queue.Full:
                pass
            thread.join(timeout=2)

    def moved(self) -> bool:
        import pyaudiowpatch as pa

        fresh = pa.PyAudio()  # the running one only knows the devices from when it started
        try:
            return str(fresh.get_default_wasapi_loopback()["name"]) != self._device
        finally:
            fresh.terminate()


def _read(blocks: queue.Queue[bytes | None], convert: Resampler, reader: SoundReader) -> None:
    left = np.zeros(0, dtype=np.float32)
    while True:
        try:
            block = blocks.get(timeout=WAIT_S * 2)
        except queue.Empty:
            reader.nothing(WAIT_S * 2)
            continue
        if block is None:
            reader.nothing(3)  # what was being said when it ended still counts
            return
        try:
            left = np.concatenate([left, convert(block)])
            while len(left) >= FRAME_SAMPLES:
                reader.feed(left[:FRAME_SAMPLES])
                left = left[FRAME_SAMPLES:]
        except Exception as err:  # types only, never words
            logger.warning("a moment of the PC's sound was lost (%s)", type(err).__name__)
