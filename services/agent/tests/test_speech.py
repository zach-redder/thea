"""Turning a streamed reply into sentences worth saying out loud."""

import pytest

from thea_agent.runtime.speech import SentenceSplitter, speakable


def split(*pieces: str) -> list[str]:
    splitter = SentenceSplitter()
    return [s for p in pieces for s in splitter.feed(p)] + splitter.flush()


def test_sentences_come_out_as_soon_as_they_are_finished() -> None:
    splitter = SentenceSplitter()
    assert splitter.feed("You're clear until") == []
    assert splitter.feed(" noon. Then") == ["You're clear until noon."]
    assert splitter.flush() == ["Then"]


@pytest.mark.parametrize(
    "text", ["It's 3.5 miles away.", "Dr. Lee moved it to 4 p.m. on Friday.", "Try e.g. the blue one."]
)
def test_dots_inside_a_sentence_do_not_split_it(text: str) -> None:
    assert split(text) == [text]


def test_a_very_short_opener_is_said_with_what_follows() -> None:
    assert split("Hey. ", "You're free tonight. ") == ["Hey. You're free tonight."]


def test_a_long_first_sentence_breaks_at_a_comma_so_she_starts_sooner() -> None:
    text = "You've got the design review at ten with the whole team in the big room, " + "and then " * 20 + "lunch."
    first, *rest = split(text)
    assert first.endswith("big room,")
    assert rest


def test_only_the_opener_breaks_early() -> None:
    clause = "You've got the design review with the whole team at ten, then lunch with your brother, and more"
    splitter = SentenceSplitter()
    assert splitter.feed(clause) == [
        "You've got the design review with the whole team at ten, then lunch with your brother,"
    ]
    assert splitter.feed(" after that, then a walk with the dog, then dinner") == []


def test_code_is_never_read_out() -> None:
    assert split("Run this:\n```bash\nrm -rf x. y\n```\nThat's it.") == ["Run this:", "That's it."]


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("**Three** things, `now`", "Three things, now"),
        ("- Milk", "Milk"),
        ("## Today", "Today"),
        ("See [the PR](https://x.test/1)", "See the PR"),
        ("It's at https://example.com/a?b=c", "It's at the link"),
        ("It's 72°F out", "It's 72 degrees out"),
        ("[shouting] hello", "shouting hello"),  # ElevenLabs reads [tags] as stage directions
        ("Nice 🎉", "Nice"),
        ("---", ""),
    ],
)
def test_speakable(written: str, spoken: str) -> None:
    assert speakable(written) == spoken
