"""Whether words were for her, and whether the sentence is over. Conversation, not walkie-talkie."""

import pytest

from thea_voice.input.relevance_filter import addressed
from thea_voice.input.sentence import patience

HER_WORDS = "You have two meetings today, the first one is at ten with the design team."


@pytest.mark.parametrize(
    "words",
    [
        "Wait, move the first one.",
        "No, I meant tomorrow.",
        "Hold on.",
        "Can you cancel it?",
        "What about Friday?",
        "Actually, open Spotify instead.",
        "stop",
        "Skip that, tell me the weather.",
    ],
)
def test_talking_to_her_counts_even_while_she_talks(words: str) -> None:
    assert addressed(words, her_words=HER_WORDS) >= 0.8


@pytest.mark.parametrize(
    "words",
    [
        "the first one is at ten",
        "meetings today the first one is at ten with the design",
        "Okay.",
        "Mm-hmm, yeah.",
        "Where did I put my keys?",
        "Ugh, this stupid thing.",
        "Let me just finish this.",
        "Oh my god, what is wrong with me.",
    ],
)
def test_her_own_echo_and_muttering_do_not(words: str) -> None:
    assert addressed(words, her_words=HER_WORDS) < 0.5


def test_a_plain_statement_is_in_between() -> None:
    assert 0.5 <= addressed("The blue one looks better.", her_words=HER_WORDS) < 0.8


def test_after_her_question_nearly_anything_is_an_answer() -> None:
    assert addressed("Yeah.", her_words="Want me to move it?", asked_back=True) >= 0.5
    assert addressed("I need to think about it.", her_words="Want me to move it?", asked_back=True) >= 0.5
    assert addressed("Hello!", her_words="Want me to move it?", asked_back=True) < 0.5


@pytest.mark.parametrize("words", ["Hey Thea, can you", "Open the", "I was thinking, and", "Remind me to.", "So, um"])
def test_an_unfinished_sentence_is_waited_for(words: str) -> None:
    assert patience(words) >= 1.8


@pytest.mark.parametrize("words", ["What time is it?", "Turn it on.", "What is that for?"])
def test_a_finished_one_is_answered_quickly(words: str) -> None:
    assert patience(words) <= 0.6


def test_without_a_clue_she_waits_for_a_breath() -> None:
    assert 0.6 < patience("play some music") <= 1.0
    assert patience(None) == patience("play some music")


ASKED = "Want me to send the money to Sam, or should I cancel the transfer first?"


@pytest.mark.parametrize("words", ["send the money to Sam", "should I cancel the transfer first", "the transfer first"])
def test_her_own_question_coming_back_is_never_an_answer_to_it(words: str) -> None:
    assert addressed(words, her_words=ASKED, asked_back=True, over_her=True) < 0.5


def test_a_long_echo_after_her_question_is_still_an_echo() -> None:
    assert addressed("should I cancel the transfer first", her_words=ASKED, asked_back=True) < 0.5
    assert addressed("The transfer.", her_words=ASKED, asked_back=True) >= 0.5  # a short answer borrows her words


def test_a_yes_while_she_is_still_talking_is_not_an_answer_yet() -> None:
    assert addressed("Yeah.", her_words=ASKED, asked_back=True, over_her=True) < 0.5
