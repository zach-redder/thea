"""Whose voice it is: learned from a few sentences, kept as numbers, and unsure when it can't tell."""

from pathlib import Path

import numpy as np
import pytest

from thea_voice.buffer import Audio
from thea_voice.input.voiceprint import NEEDED_S, Voices

RATE = 16_000
ZACH, GUEST, BLEND, HOARSE = 0.1, 0.2, 0.3, 0.4


def talk(who: float, seconds: float) -> Audio:
    return np.full(round(seconds * RATE), who, dtype=np.float32)


def embed(audio: Audio) -> Audio:
    """Loudness stands in for the voice."""
    angle = {ZACH: 0.0, GUEST: np.pi / 2, BLEND: np.arccos(0.28), HOARSE: np.arccos(0.36)}[round(float(audio[0]), 2)]
    return np.array([np.cos(angle), np.sin(angle)], dtype=np.float32)


@pytest.fixture
def voices(tmp_path: Path) -> Voices:
    return Voices(tmp_path / "data" / "voiceprint.json", embed=embed)


def learn(voices: Voices, *pieces: Audio) -> bool:
    voices.start()
    return any([voices.learn(piece) for piece in pieces])


def test_nobody_is_told_apart_before_she_has_learned_a_voice(voices: Voices) -> None:
    assert not voices.known and voices.who(talk(ZACH, 4)) is None


def test_after_learning_she_knows_who_is_who(voices: Voices) -> None:
    assert not learn(voices, talk(ZACH, 9))
    status = voices.status()
    assert (status.learning, status.known, status.seconds, status.needed) == (True, False, 9, NEEDED_S)
    assert voices.learn(talk(ZACH, 12))
    status = voices.status()
    assert (status.learning, status.known, status.problem) == (False, True, None)
    assert voices.who(talk(ZACH, 3)) == "owner"
    assert voices.who(talk(GUEST, 3)) == "other"


def test_she_says_nothing_when_it_could_be_either(voices: Voices) -> None:
    learn(voices, talk(ZACH, 21))
    assert voices.who(talk(BLEND, 3)) is None
    assert voices.who(talk(GUEST, 1.5)) is None, "too short to turn anyone away for"
    assert voices.who(talk(ZACH, 0.5)) is None


def test_a_bit_off_is_probably_him(voices: Voices) -> None:
    learn(voices, talk(ZACH, 21))
    assert voices.who(talk(HOARSE, 3)) == "likely"
    assert voices.who(talk(HOARSE, 1)) is None


def test_it_is_kept_as_numbers_only_and_survives_a_restart(voices: Voices, tmp_path: Path) -> None:
    learn(voices, talk(ZACH, 21))
    files = [f for f in tmp_path.rglob("*") if f.is_file()]
    assert [f.name for f in files] == ["voiceprint.json"] and files[0].stat().st_size < 20_000
    again = Voices(files[0], embed=embed)
    assert again.known and again.who(talk(GUEST, 3)) == "other"


def test_forgetting_deletes_it(voices: Voices, tmp_path: Path) -> None:
    learn(voices, talk(ZACH, 21))
    voices.forget()
    assert not voices.known and not [f for f in tmp_path.rglob("*") if f.is_file()]


def test_two_voices_at_once_are_not_learned(voices: Voices) -> None:
    learn(voices, talk(ZACH, 21))
    assert not learn(voices, talk(ZACH, 12), talk(GUEST, 9))
    status = voices.status()
    assert status.problem and not status.learning
    assert voices.who(talk(ZACH, 3)) == "owner", "the old one still counts"


def test_cancelling_keeps_what_was_there(voices: Voices) -> None:
    learn(voices, talk(ZACH, 21))
    learn(voices, talk(GUEST, 9))
    voices.cancel()
    assert not voices.status().learning and voices.who(talk(GUEST, 3)) == "other"


def test_a_damaged_file_is_as_good_as_none(tmp_path: Path) -> None:
    path = tmp_path / "voiceprint.json"
    path.write_text("{")
    assert not Voices(path, embed=embed).known


def test_without_the_model_she_says_what_is_missing(tmp_path: Path) -> None:
    voices = Voices(tmp_path / "v.json", model=tmp_path / "missing.onnx")
    status = voices.status()
    assert not status.available and status.problem
    assert voices.who(talk(ZACH, 3)) is None
