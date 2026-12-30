"""What the PC plays, written into a running transcript (docs/modes-and-commands.md)."""

from concurrent.futures import Future
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from thea_contracts import RoomSettings
from thea_voice.buffer import Audio
from thea_voice.input.computer import Resampler, SoundReader
from thea_voice.input.vad import FRAME_SAMPLES, SAMPLE_RATE
from thea_voice.output.speakers import RoomSpeaker
from thea_voice.room import Room

LOUD, QUIET = np.full(FRAME_SAMPLES, 0.5, np.float32), np.zeros(FRAME_SAMPLES, np.float32)


@pytest.mark.parametrize("rate", [48_000, 44_100, 16_000])
def test_any_sound_card_becomes_16_khz_mono_without_clicks(rate: int) -> None:
    t = np.arange(rate) / rate
    tone = 0.5 * np.sin(2 * np.pi * 440 * t)
    stereo = (np.repeat(tone, 2) * 32767).astype("<i2").tobytes()
    convert, size = Resampler(rate, 2), 4 * 1021  # an awkward block size
    out = np.concatenate([convert(stereo[i : i + size]) for i in range(0, len(stereo), size)])
    assert abs(len(out) - SAMPLE_RATE) < 40
    middle = out[1000:-1000]
    assert 0.47 < np.abs(middle).max() < 0.53
    assert np.abs(np.diff(middle)).max() < 0.1  # a 440 Hz tone never jumps more than this


def test_what_only_dogs_hear_does_not_turn_into_noise() -> None:
    t = np.arange(48_000) / 48_000
    tone = (0.5 * np.sin(2 * np.pi * 15_000 * t) * 32767).astype("<i2").tobytes()
    assert np.abs(Resampler(48_000, 1)(tone)[500:]).max() < 0.05


def reader(notes: list[str], *words: str, her_words: str = "") -> SoundReader:
    said = iter(words)

    def submit(work: Any) -> Future[str]:
        future: Future[str] = Future()
        future.set_result(work())
        return future

    return SoundReader(
        detect=lambda frame: float(frame.max() > 0.1),
        transcribe=lambda audio: next(said),
        submit=submit,
        note=notes.append,
        her_words=lambda: her_words,
    )


def play(r: SoundReader, frame: Audio, seconds: float) -> None:
    for _ in range(round(seconds * SAMPLE_RATE / FRAME_SAMPLES)):
        r.feed(frame)


def test_each_thing_said_becomes_a_line() -> None:
    notes: list[str] = []
    r = reader(notes, "Can everyone see my screen?", " ")
    play(r, LOUD, 1.5)
    assert notes == []
    play(r, QUIET, 1.5)
    assert notes == ["Can everyone see my screen?"]
    play(r, LOUD, 1)
    play(r, QUIET, 1.5)
    assert len(notes) == 1  # nothing was understood


def test_sound_that_just_stops_coming_still_ends_the_sentence() -> None:
    """Windows sends nothing at all while nothing plays."""
    notes: list[str] = []
    r = reader(notes, "See you Monday.")
    play(r, LOUD, 1)
    for _ in range(12):
        r.nothing(0.1)
    assert notes == ["See you Monday."]


def test_her_own_voice_is_left_out() -> None:
    notes: list[str] = []
    r = reader(notes, "The meeting is at three.", her_words="Sure. The meeting is at three.")
    play(r, LOUD, 1)
    play(r, QUIET, 1.5)
    assert notes == []


class FakeSound:
    def __init__(self, working: bool = True) -> None:
        self.open, self.working = False, working

    def start(self) -> None:
        if not self.working:
            raise OSError("no device")
        self.open = True

    def close(self) -> None:
        self.open = False

    def moved(self) -> bool:
        return False


class Agent:
    wanted = RoomSettings(listening=True)

    async def settings(self) -> RoomSettings:
        return self.wanted


class QuietRoom(Room):
    def _open(self) -> None:
        self._listener.reset()
        self._stream = SimpleNamespace(close=lambda: None)
        self._last_frame = float("inf")


def room(sound: FakeSound) -> QuietRoom:
    agent: Any = Agent()
    return QuietRoom("office", agent=agent, speaker=RoomSpeaker(), transcribe=lambda a: "", computer=lambda note: sound)


async def test_the_pc_is_only_heard_while_a_transcript_runs() -> None:
    sound = FakeSound()
    r = room(sound)
    seen = []
    for listening, recording in [(True, False), (True, True), (True, False), (True, True), (False, True)]:
        r._agent.wanted = RoomSettings(listening=listening, recording=recording)  # type: ignore[attr-defined]
        await r._check()
        seen.append(sound.open)
    assert seen == [False, True, False, True, False]


async def test_he_is_told_when_the_pc_cannot_be_heard() -> None:
    r = room(FakeSound(working=False))
    r._agent.wanted = RoomSettings(listening=True, recording=True)  # type: ignore[attr-defined]
    await r._check()
    status = r.status()
    assert status.listening and status.problem is not None and "PC" in status.problem
    r._agent.wanted = RoomSettings(listening=True)  # type: ignore[attr-defined]
    await r._check()
    assert r.status().problem is None
