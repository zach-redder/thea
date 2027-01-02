"""When ElevenLabs can't speak, a voice on this computer does."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import numpy as np
import pytest

from thea_contracts import Delivery
from thea_voice.output.backup import Backup, at_rate, trimmed
from thea_voice.output.kept import Kept
from thea_voice.output.tts import OutOfCredits, SpeechUnavailable


class Voice:
    def __init__(self, sound: bytes, name: str) -> None:
        self.sound, self.name = sound, name
        self.fails: Exception | None = None
        self.breaks = False
        self.asked = 0
        self.credits: int | None = None
        self.looked = 0

    async def credits_left(self) -> int | None:
        self.looked += 1
        return self.credits

    async def stream(
        self, text: str, voice: str, previous_text: str | None = None, delivery: Delivery | None = None
    ) -> AsyncIterator[bytes]:
        self.asked += 1
        if self.fails:
            raise self.fails
        yield self.sound
        if self.breaks:
            raise SpeechUnavailable("gone")


def said(mouth: Backup) -> bytes:
    async def all_of_it() -> bytes:
        return b"".join([chunk async for chunk in mouth.stream("Hello.", "v")])

    return asyncio.run(all_of_it())


def make() -> tuple[Voice, Voice, list[float], Backup]:
    hers, local, now = Voice(b"hers", "eleven"), Voice(b"local", "local"), [0.0]
    return hers, local, now, Backup(hers, local, clock=lambda: now[0])


def test_her_own_voice_whenever_it_works() -> None:
    _, local, _, mouth = make()
    assert (said(mouth), mouth.name, local.asked) == (b"hers", "eleven", 0)


def test_out_of_credits_she_speaks_anyway_and_does_not_ask_every_time() -> None:
    hers, _, now, mouth = make()
    hers.fails = OutOfCredits("ElevenLabs is out of credits.")
    assert [said(mouth), said(mouth)] == [b"local", b"local"]
    assert (hers.asked, mouth.name) == (1, "local")
    hers.fails = None
    now[0] = 3601.0
    assert (said(mouth), mouth.name) == (b"hers", "eleven")


def test_new_credits_are_noticed_within_a_minute() -> None:
    hers, _, now, mouth = make()
    hers.fails = OutOfCredits("out")
    said(mouth)
    hers.fails, hers.credits = None, 30_000
    now[0] = 30.0
    assert (said(mouth), hers.looked) == (b"local", 0)
    now[0] = 61.0
    assert (said(mouth), hers.looked, mouth.name) == (b"hers", 1, "eleven")


@pytest.mark.parametrize("left", [0, 40, None])
def test_without_enough_of_them_she_keeps_the_voice_she_has(left: int | None) -> None:
    hers, _, now, mouth = make()
    hers.fails = OutOfCredits("out")
    said(mouth)
    hers.credits = left
    now[0] = 61.0
    assert [said(mouth), said(mouth)] == [b"local", b"local"]
    assert (hers.asked, hers.looked) == (1, 1)


def test_a_hiccup_is_forgotten_sooner() -> None:
    hers, _, now, mouth = make()
    hers.fails = SpeechUnavailable("ElevenLabs can't be reached.")
    said(mouth)
    hers.fails = None
    now[0] = 31.0
    assert said(mouth) == b"hers"


def test_a_sentence_is_never_said_in_two_voices() -> None:
    hers, _, _, mouth = make()
    hers.breaks = True
    with pytest.raises(SpeechUnavailable):
        said(mouth)
    assert said(mouth) == b"local"


def test_if_neither_can_speak_the_reason_is_the_first_ones() -> None:
    hers, local, _, mouth = make()
    hers.fails, local.fails = OutOfCredits("out of credits"), SpeechUnavailable("no model")
    for _ in range(2):
        with pytest.raises(SpeechUnavailable, match="out of credits"):
            said(mouth)


def test_a_reaction_made_by_the_other_voice_is_not_kept_as_hers(tmp_path: Path) -> None:
    hers, _, now, mouth = make()
    kept = Kept(mouth, tmp_path)
    hers.fails = OutOfCredits("out")
    assert asyncio.run(kept.get("On it.", "v")) == b"local"
    hers.fails = None
    now[0] = 3601.0
    assert asyncio.run(kept.get("On it.", "v")) == b"hers"


def test_silence_around_a_word_is_cut_off() -> None:
    word = np.concatenate([np.zeros(10_000), np.ones(5_000), np.zeros(20_000)]).astype(np.float32)
    assert 5_000 < len(trimmed(word, 24_000)) < 11_000
    assert len(trimmed(np.zeros(100, dtype=np.float32), 24_000)) == 100


def test_a_tone_stays_the_same_tone_at_another_rate() -> None:
    tone = 0.5 * np.sin(2 * np.pi * 440 * np.arange(44_100) / 44_100)
    out = at_rate(tone.astype(np.float32), 44_100, 24_000)
    assert len(out) == 24_000
    assert int(np.abs(np.fft.rfft(out)).argmax()) == 440
    assert np.abs(out).max() == pytest.approx(0.5, abs=0.02)
