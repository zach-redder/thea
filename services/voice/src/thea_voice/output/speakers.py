"""This computer's own speakers: plays her voice in the room, gaplessly, until someone interrupts.

Several synchronized rooms (Snapcast, see snapcast.py) would sit behind the same few methods.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from thea_contracts import SPEECH_SAMPLE_RATE as RATE
from thea_contracts import phrase_key

logger = logging.getLogger(__name__)


class Interrupted(Exception):
    """Someone talked over this reply; the rest of it isn't wanted."""


def _tone(*notes: tuple[float, float]) -> bytes:
    """Soft sine notes, (frequency, start second): quiet enough for the night, clear enough to notice."""
    length = max(start for _, start in notes) + 0.28
    t = np.arange(round(length * RATE)) / RATE
    sound = np.zeros_like(t)
    for frequency, start in notes:
        at = np.clip(t - start, 0, None)
        shape = np.minimum(at / 0.012, 1) * np.exp(-at * 14)
        sound += shape * (np.sin(2 * np.pi * frequency * at) + 0.25 * np.sin(4 * np.pi * frequency * at))
    return bytes((sound * 0.11 * 32767).astype("<i2").tobytes())


CHIMES = {
    "wake": _tone((659.3, 0.0), (987.8, 0.09)),  # rising: go ahead
    "heard": _tone((987.8, 0.0)),  # got it, thinking
    "failed": _tone((330.0, 0.0), (311.1, 0.14)),  # low and flat: she heard, but nothing will come of it
    "off": _tone((659.3, 0.0), (440.0, 0.09)),  # falling: done
}


AFTER_MURMUR = bytes(round(0.12 * RATE) * 2)  # a breath between "mm-hm" and the answer
MURMUR_ECHO_S = 4.0


def _key(words: str) -> str:
    return phrase_key(words.replace("-", " "))


ECHO_LASTS_S = 10.0  # how long after a sentence the microphone may still be busy with it


@dataclass
class _Sentence:
    text: str
    ends: int | None = None  # its last byte, counted from the first she ever played
    over_at: float | None = None  # when that byte was played


class RoomSpeaker:
    def __init__(self, device: str | None = None) -> None:
        self._device = device
        self._lock = threading.Lock()
        self._speech = bytearray()
        self._chime = bytearray()
        self._murmur = bytearray()
        self._murmured = ("", 0.0)  # the last one, and when
        self._odd = b""  # half a sample, waiting for its other half
        self._reply: str | None = None
        self._refused: str | None = None
        self._stream: Any = None
        self._asked_at: float | None = None
        self._asked_back = False
        self._sentences: list[_Sentence] = []
        self._written = 0

    @property
    def asked_back(self) -> bool:
        """Whether the last thing she said was a question, so a bare "yeah" is an answer to it."""
        return self._asked_back

    @property
    def her_words(self) -> str:
        """What the microphone may be hearing back: all she has yet to say, and what she just said."""
        with self._lock:
            now = time.monotonic()
            self._sentences = [s for s in self._sentences if s.over_at is None or now - s.over_at < ECHO_LASTS_S]
            return " ".join(s.text for s in self._sentences)

    def _played(self) -> None:
        """Notes which sentences are over. The lock is held."""
        now, played = time.monotonic(), self._written - len(self._speech)
        for sentence in self._sentences:
            if sentence.over_at is None and sentence.ends is not None and sentence.ends <= played:
                sentence.over_at = now

    def saying(self, text: str) -> None:
        with self._lock:
            if self._sentences and self._sentences[-1].ends is None:
                self._sentences[-1].ends = self._written  # its voice never came
            self._sentences.append(_Sentence(text))
            self._played()
        self._asked_back = text.rstrip(" \"'”’").endswith("?")

    def asked(self, at: float) -> None:
        """Someone finished asking at `at`; the wait until her first sound is logged against the budget."""
        self._asked_at = at

    @property
    def speaking(self) -> bool:
        return bool(self._speech)

    @property
    def queued(self) -> float:
        """Seconds until something added now would be heard."""
        return (len(self._murmur) + len(self._speech)) / 2 / RATE

    def murmur(self, text: str, pcm: bytes, reply_id: str | None) -> None:
        """A sign that she heard, before the answer. Whoever goes on talking isn't interrupting her."""
        with self._lock:
            if reply_id is not None and reply_id == self._refused:
                raise Interrupted
            self._reply, self._odd = reply_id, b""
            self._murmur[:] = pcm[: len(pcm) - len(pcm) % 2] + AFTER_MURMUR
            self._murmured = (_key(text), time.monotonic() + len(pcm) / 2 / RATE)
            if self._asked_at is not None:
                logger.info("reacted %.0f ms after they stopped talking", (time.monotonic() - self._asked_at) * 1000)

    def murmured(self, words: str) -> bool:
        """Whether these words are only the microphone hearing that."""
        text, over = self._murmured
        return bool(text) and _key(words) == text and time.monotonic() - over < MURMUR_ECHO_S

    def write(self, pcm: bytes, reply_id: str | None) -> None:
        with self._lock:
            if reply_id is not None and reply_id == self._refused:
                raise Interrupted
            if reply_id != self._reply:
                self._reply, self._odd = reply_id, b""
            pcm = self._odd + pcm
            whole = len(pcm) - len(pcm) % 2
            self._speech += pcm[:whole]
            self._written += whole
            if self._sentences:
                self._sentences[-1].ends, self._sentences[-1].over_at = self._written, None
            if self._asked_at is not None:
                waited, self._asked_at = time.monotonic() - self._asked_at, None
                logger.info("first sound %.0f ms after they stopped talking", waited * 1000)
            self._odd = pcm[whole:]

    def interrupt(self) -> None:
        with self._lock:
            self._speech.clear()
            self._murmur.clear()
            for sentence in self._sentences:
                sentence.ends = self._written if sentence.ends is None else sentence.ends
            self._played()
            self._odd = b""
            self._refused = self._reply

    def chime(self, name: str) -> None:
        with self._lock:
            self._chime[:] = CHIMES[name]

    def fill(self, out: Any) -> None:
        """The sound card asking for the next samples (16-bit mono). Called from its own thread."""
        size = len(out)
        with self._lock:
            speech = bytes(self._murmur[:size])
            del self._murmur[:size]
            room = size - len(speech)
            speech += bytes(self._speech[:room])
            del self._speech[:room]
            self._played()
            chime = bytes(self._chime[:size])
            del self._chime[:size]
        if chime:
            mixed = np.zeros(size // 2, dtype=np.int32)
            for part in (speech, chime):
                samples = np.frombuffer(part, dtype="<i2")
                mixed[: len(samples)] += samples
            out[:] = np.clip(mixed, -32768, 32767).astype("<i2").tobytes()
        else:
            out[:] = speech.ljust(size, b"\0")

    # --- the device

    def open(self) -> None:
        if self._stream is not None:
            return
        import sounddevice as sd

        def callback(out: Any, frames: int, when: Any, status: Any) -> None:
            self.fill(out)

        self._stream = sd.RawOutputStream(
            samplerate=RATE, channels=1, dtype="int16", device=self._device, latency="low", callback=callback
        )
        self._stream.start()

    def close(self) -> None:
        stream, self._stream = self._stream, None
        self.interrupt()
        if stream is not None:
            stream.close()
