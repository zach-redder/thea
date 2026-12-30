"""Finding "Hey THEA" in what was said, however the speech recognizer spelled it."""

import pytest

from thea_voice.input.wake_word import WakePhrase

WAKE = WakePhrase("THEA awaken")


@pytest.mark.parametrize(
    ("heard", "request_"),
    [
        ("Hey Thea, what's on my calendar today?", "what's on my calendar today?"),
        ("Hey, THEA. Turn off the lights.", "Turn off the lights."),
        ("Hey Tia what time is it", "what time is it"),
        ("Hey, Theia, play some music.", "play some music."),
        ("Okay Thea, stop.", "stop."),
        ("Um, hey Thea, are you there?", "are you there?"),
        ("Hey Thea.", ""),
        ("Thea, what's the weather?", "what's the weather?"),
        ("Thea awaken.", ""),
        ("THEA, awaken! What's next?", "What's next?"),
    ],
)
def test_her_name_wakes_her_and_the_rest_is_the_request(heard: str, request_: str) -> None:
    assert WAKE.after(heard) == request_


@pytest.mark.parametrize(
    "heard",
    [
        "",
        "I think the theater is closed on Monday.",
        "Hey there, how are you?",
        "Hey the other one is better.",
        "Did you ask Thea about it?",
        "Thea is what I called the project.",
        "Would you like some tea?",
        "They, uh, went home.",
        "Thea.",  # what noise turns into, with her name as the hint
        "Thea",
    ],
)
def test_ordinary_talk_does_not(heard: str) -> None:
    assert WAKE.after(heard) is None


def test_hey_thea_works_even_when_no_phrase_is_set() -> None:
    assert WakePhrase(None).after("Hey Thea, hello") == "hello"


def test_the_phrase_is_text_not_a_pattern() -> None:
    assert WakePhrase("wake (up").after("Wake (up please") == "please"
