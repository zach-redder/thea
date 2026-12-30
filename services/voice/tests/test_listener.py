"""The room microphone's decisions: what's passed on, what's dropped, and when she stops talking."""

from collections.abc import Callable
from concurrent.futures import Future

import numpy as np
import pytest

from thea_contracts import TriggerSource, VoiceUtterance, phrase_key
from thea_voice.input.vad import FRAME_SAMPLES
from thea_voice.input.voiceprint import Who
from thea_voice.input.wake_word import WakePhrase
from thea_voice.pipeline import FRAME_S, Listener

FRAME = np.zeros(FRAME_SAMPLES, dtype=np.float32)


class FakeSpeaker:
    def __init__(self) -> None:
        self.speaking = False
        self.asked_back = False
        self.her_words = ""
        self.murmurs: list[str] = []
        self.interrupted = 0
        self.chimes: list[str] = []

    def interrupt(self) -> None:
        self.interrupted += 1
        self.speaking = False

    def chime(self, name: str) -> None:
        self.chimes.append(name)

    def asked(self, at: float) -> None: ...

    def murmured(self, words: str) -> bool:
        return phrase_key(words.replace("-", " ")) in self.murmurs


class Room:
    def __init__(self) -> None:
        self.speaker = FakeSpeaker()
        self.sent: list[VoiceUtterance] = []
        self.commands: list[str] = []
        self.noted: list[str] = []
        self.states: list[str] = []
        self.words = ""
        self.transcribed: list[int] = []
        self.voice: Who | None = None
        self.knows = False  # whether it has learned his voice
        self.learning = False
        self.learned = 0

        def transcribe(audio: np.ndarray) -> str:
            self.transcribed.append(len(audio))
            return self.words

        def submit[T](work: Callable[[], T]) -> "Future[T]":
            future: Future[T] = Future()
            try:
                future.set_result(work())
            except Exception as err:
                future.set_exception(err)
            return future

        self.listener = Listener(
            room="office",
            wake=WakePhrase(None),
            transcribe=transcribe,
            speaker=self.speaker,
            publish=self.sent.append,
            command=self.commands.append,
            submit=submit,
            note=self.noted.append,
            activity=self.states.append,
            identify=lambda audio: submit(lambda: self.voice),
            learn=self.learn,
            knows=lambda: self.knows,
        )

    def learn(self, audio: np.ndarray) -> bool:
        self.learned += self.learning
        return self.learning

    def quiet(self, seconds: float) -> None:
        for _ in range(round(seconds / FRAME_S)):
            self.listener.feed(FRAME, 0.01)

    def say(self, words: str, seconds: float = 1.0) -> None:
        self.words = words
        for _ in range(round(seconds / FRAME_S)):
            self.listener.feed(FRAME, 0.9)
        self.quiet(1.0)


@pytest.fixture
def room() -> Room:
    return Room()


def test_hey_thea_with_a_request_goes_to_the_agent(room: Room) -> None:
    room.say("Hey Thea, what's on today?")
    [said] = room.sent
    assert (said.transcript, said.room, said.source) == ("what's on today?", "office", TriggerSource.WAKE_WORD)
    assert said.addressed == 1.0
    assert room.speaker.chimes == ["heard"]


def test_talk_that_is_not_for_her_is_dropped(room: Room) -> None:
    room.say("Did you see the game last night?")
    assert room.sent == [] and room.speaker.chimes == []


def test_what_is_dropped_is_never_logged(room: Room, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("DEBUG"):
        room.say("My secret is safe with you.")
        room.say("Hey Thea, my other secret.")
    assert "secret" not in caplog.text


def test_just_her_name_opens_the_floor(room: Room) -> None:
    room.say("Hey Thea.")
    assert room.sent == [] and room.speaker.chimes == ["wake"]
    room.say("What time is it?")
    [said] = room.sent
    assert (said.transcript, said.source) == ("What time is it?", TriggerSource.AMBIENT)
    assert 0.85 <= said.addressed < 1


def test_the_floor_closes_again(room: Room) -> None:
    room.say("Hey Thea.")
    room.quiet(13)
    room.say("Could you come over?")
    assert room.sent == []


def test_a_follow_up_after_her_answer_needs_no_name(room: Room) -> None:
    room.speaker.speaking = True
    room.quiet(2)
    room.speaker.speaking = False
    room.quiet(1)
    room.say("And tomorrow?")
    assert [s.transcript for s in room.sent] == ["And tomorrow?"]


def test_she_does_not_answer_herself(room: Room) -> None:
    room.speaker.speaking = True
    room.say("You have two meetings, the first at ten.")
    assert room.sent == [] and room.speaker.interrupted == 0


def test_her_own_last_words_are_not_a_follow_up(room: Room) -> None:
    """The room still rings as she finishes: what began while she spoke is hers."""
    room.speaker.speaking = True
    for _ in range(20):
        room.listener.feed(FRAME, 0.9)
    room.speaker.speaking = False
    room.say("the first at ten.")
    assert room.sent == []


def test_her_name_interrupts_her(room: Room) -> None:
    room.speaker.speaking = True
    room.say("Hey Thea, actually make it eleven.")
    assert room.speaker.interrupted >= 1
    assert [s.transcript for s in room.sent] == ["actually make it eleven."]


@pytest.mark.parametrize("words", ["Hey Thea, stop.", "Hey Thea, that's all.", "Hey Thea, never mind."])
def test_stop_stops_her_and_whatever_she_was_doing(room: Room, words: str) -> None:
    room.speaker.speaking = True
    room.say(words)
    assert room.sent == [] and room.commands == ["stop"] and room.speaker.interrupted >= 1
    room.say("And another thing.")
    assert room.sent == []


@pytest.mark.parametrize("words", ["Hey Thea, stop listening.", "Hey Thea, mute yourself"])
def test_stop_listening_turns_the_microphone_off(room: Room, words: str) -> None:
    room.say(words)
    assert room.sent == [] and room.commands == ["mute"]


def test_a_cough_is_not_transcribed(room: Room) -> None:
    room.say("x", seconds=0.1)
    assert room.transcribed == []


def test_words_are_read_during_the_pause_so_the_answer_comes_sooner(room: Room) -> None:
    room.words = "Hey Thea, hello."
    for _ in range(round(1 / FRAME_S)):
        room.listener.feed(FRAME, 0.9)
    room.quiet(0.35)
    assert len(room.transcribed) == 1 and room.sent == []
    room.quiet(0.4)
    assert len(room.transcribed) == 1 and len(room.sent) == 1


def test_carrying_on_after_a_breath_is_one_sentence(room: Room) -> None:
    for _ in range(30):
        room.listener.feed(FRAME, 0.9)
    room.quiet(0.35)
    room.say("Hey Thea, turn on the lights and close the blinds.")
    assert len(room.sent) == 1
    assert room.transcribed[-1] > room.transcribed[0]


def test_the_start_of_the_first_word_is_kept(room: Room) -> None:
    room.quiet(2)
    room.say("Hey Thea, hi.", seconds=1.0)
    assert room.transcribed[0] >= (1.0 + 0.25) * 16_000


def test_noise_that_never_stops_is_cut_off(room: Room) -> None:
    for _ in range(round(60 / FRAME_S)):
        room.listener.feed(FRAME, 0.9)
    assert room.transcribed and max(room.transcribed) <= 21 * 16_000


def test_a_failed_transcription_does_not_stop_the_listening(room: Room) -> None:
    original = room.listener._transcribe

    def broken(audio: np.ndarray) -> str:
        raise RuntimeError("GPU went away")

    room.listener._transcribe = broken
    room.say("Hey Thea, one.")
    room.listener._transcribe = original
    room.say("Hey Thea, two.")
    assert [s.transcript for s in room.sent] == ["two."]


@pytest.mark.parametrize("noise", ["Thea", "Thea.", "THEA!"])
def test_noise_that_reads_as_her_name_is_not_a_follow_up(room: Room, noise: str) -> None:
    room.say("Hey Thea.")
    room.say(noise)
    assert room.sent == []


def she_says(room: Room, *, question: bool) -> None:
    room.speaker.speaking, room.speaker.asked_back = True, question
    room.quiet(2)
    room.speaker.speaking = False
    room.quiet(1)


@pytest.mark.parametrize("words", ["Okay.", "Hello?", "Oh okay, cool.", "Yeah.", "Thank you.", "Mm-hmm.", "All right."])
def test_a_passing_word_after_her_answer_is_not_a_request(room: Room, words: str) -> None:
    she_says(room, question=False)
    room.say(words)
    assert room.sent == [] and room.speaker.chimes == [] and room.speaker.interrupted == 0
    room.say("And tomorrow?")  # still listening for a real one
    assert [s.transcript for s in room.sent] == ["And tomorrow?"]


@pytest.mark.parametrize("words", ["Yeah.", "Okay.", "No thanks.", "Sure."])
def test_the_same_word_answers_a_question_she_asked(room: Room, words: str) -> None:
    she_says(room, question=True)
    room.say(words)
    assert [s.transcript for s in room.sent] == [words]


def test_a_greeting_never_answers_a_question(room: Room) -> None:
    she_says(room, question=True)
    room.say("Hello!")
    assert room.sent == []


def test_her_name_makes_any_word_count(room: Room) -> None:
    room.say("Hey Thea, hello.")
    assert [s.transcript for s in room.sent] == ["hello."]


def test_switching_off_forgets_the_open_floor_and_half_a_sentence(room: Room) -> None:
    room.say("Hey Thea.")
    for _ in range(20):
        room.listener.feed(FRAME, 0.9)
    room.listener.reset()
    assert not room.listener.hearing
    room.say("Could you come over?")
    assert room.sent == []


def test_asleep_only_her_name_reaches_the_agent_and_nothing_chimes(room: Room) -> None:
    """The agent decides whether it was "wake up"; until then the room hears nothing from her."""
    room.listener.asleep = True
    room.say("What's the time?")
    room.quiet(1)
    room.say("Hey Thea.")
    room.quiet(1)
    assert room.sent == []
    room.say("Hey Thea, wake up.")
    room.quiet(1)
    assert [u.transcript for u in room.sent] == ["wake up."] and room.speaker.chimes == []


def test_a_phrase_said_alone_needs_no_name(room: Room) -> None:
    room.listener.phrases = frozenset({"movie time"})
    room.quiet(5)
    room.say("Movie time!")
    room.quiet(1)
    [heard] = room.sent
    assert heard.source == TriggerSource.PHRASE and heard.transcript == "Movie time!" and heard.addressed == 1.0


def test_a_phrase_inside_a_sentence_is_just_talk(room: Room) -> None:
    room.listener.phrases = frozenset({"movie time"})
    room.quiet(5)
    room.say("Is it movie time yet?")
    room.quiet(1)
    assert room.sent == []


def test_a_phrase_in_the_middle_of_a_conversation_is_just_talk(room: Room) -> None:
    room.listener.phrases = frozenset({"movie time"})
    room.quiet(5)
    room.say("So what do you want to do?")
    room.quiet(2)
    room.say("Movie time.")
    room.quiet(1)
    assert room.sent == []


def test_while_a_transcript_runs_every_sentence_is_noted_and_she_still_answers_to_her_name(room: Room) -> None:
    room.listener.recording = True
    room.quiet(5)
    room.say("The budget is fine.")
    room.quiet(1)
    room.say("Hey Thea, stop the transcript.")
    room.quiet(1)
    assert room.noted == ["The budget is fine."]  # what's said to her isn't part of it
    assert [u.transcript for u in room.sent] == ["stop the transcript."]


def test_without_a_transcript_nothing_is_noted(room: Room) -> None:
    room.quiet(5)
    room.say("The budget is fine.")
    room.quiet(1)
    assert room.noted == [] and room.sent == []


def talk(room: Room, words: str, seconds: float) -> None:
    """Still going: no pause at the end."""
    room.words = words
    for _ in range(round(seconds / FRAME_S)):
        room.listener.feed(FRAME, 0.9)


def test_talking_to_her_while_she_talks_stops_her_without_her_name(room: Room) -> None:
    room.speaker.speaking, room.speaker.her_words = True, "You have two meetings today."
    talk(room, "Wait, can you move the second one", 1.2)
    assert room.speaker.interrupted == 1  # at once, not when the sentence is over
    talk(room, "Wait, can you move the second one to Friday?", 1.0)
    room.quiet(1)
    assert [s.transcript for s in room.sent] == ["Wait, can you move the second one to Friday?"]


def test_muttering_or_her_echo_does_not_stop_her(room: Room) -> None:
    room.speaker.speaking, room.speaker.her_words = True, "You have two meetings today, the first at ten."
    for words in ("two meetings today, the first", "Where did I put my keys?", "The blue one looks better."):
        room.say(words, seconds=1.5)
    assert room.speaker.interrupted == 0 and room.sent == []


def test_muttering_after_her_answer_is_not_a_request(room: Room) -> None:
    she_says(room, question=False)
    room.say("Ugh, where did I put that.")
    assert room.sent == []


def test_a_sentence_that_trails_off_is_waited_for(room: Room) -> None:
    talk(room, "Hey Thea, can you open", 1.0)
    room.words = "Hey Thea, can you"
    room.quiet(1.4)
    assert room.sent == []
    room.say("Hey Thea, can you open the garage plans?")
    assert [s.transcript for s in room.sent] == ["can you open the garage plans?"]


def test_adding_something_before_she_answers_continues_the_request(room: Room) -> None:
    room.say("Hey Thea, open Spotify.")
    room.quiet(0.5)
    room.say("And play something quiet.")
    assert [(s.transcript, s.continues) for s in room.sent] == [
        ("open Spotify.", False),
        ("And play something quiet.", True),
    ]


def test_what_she_is_doing_is_told_as_it_changes(room: Room) -> None:
    room.say("Hey Thea.")
    talk(room, "What time is it?", 0.5)
    room.quiet(1)
    room.speaker.speaking = True
    room.quiet(1)
    room.speaker.speaking = False
    room.quiet(14)
    assert room.states == ["listening", "hearing", "idle", "speaking", "listening", "idle"]


def test_the_floor_can_be_opened_from_the_app(room: Room) -> None:
    room.listener.open_floor()
    room.quiet(0.1)
    assert room.states == ["listening"] and room.speaker.chimes == ["wake"]
    room.say("What time is it?")
    assert [s.transcript for s in room.sent] == ["What time is it?"]


def test_what_was_said_over_her_without_her_name_is_marked(room: Room) -> None:
    room.speaker.speaking, room.speaker.her_words = True, "You have two meetings today."
    room.say("Wait, cancel the second one.", seconds=1.5)
    room.speaker.speaking = False
    room.quiet(8)
    room.say("Hey Thea, what time is it?")
    assert [s.over_her for s in room.sent] == [True, False]


def test_her_question_heard_back_does_not_answer_itself(room: Room) -> None:
    room.speaker.speaking, room.speaker.asked_back = True, True
    room.speaker.her_words = "Should I cancel the transfer first?"
    room.say("Should I cancel the transfer first?", seconds=1.5)
    assert room.sent == [] and room.speaker.interrupted == 0


def test_whose_voice_it_was_goes_along(room: Room) -> None:
    everyone: list[Who | None] = ["owner", "other", None]
    for voice in everyone:
        room.voice = voice
        room.say("Hey Thea, what's on today?")
    assert [s.speaker for s in room.sent] == ["owner", "other", None]


def test_someone_else_needs_her_name(room: Room) -> None:
    room.voice = "other"
    room.listener.phrases = frozenset({"movie time"})
    room.quiet(5)
    room.say("Movie time.")
    room.speaker.speaking = True
    room.quiet(2)
    room.speaker.speaking = False
    room.quiet(1)
    room.say("What's the weather tomorrow?")
    assert room.sent == []


def test_anyone_may_tell_her_to_stop(room: Room) -> None:
    room.speaker.speaking = True
    room.quiet(2)
    room.speaker.speaking = False
    room.quiet(1)
    room.voice = "other"
    room.say("Stop.")
    assert room.commands == ["stop"]


def answers(room: Room, seconds: float = 2) -> None:
    room.speaker.speaking = True
    room.quiet(seconds)
    room.speaker.speaking = False
    room.quiet(1)


def heard(room: Room) -> list[tuple[str, str | None]]:
    return [(s.transcript, s.speaker) for s in room.sent]


def test_someone_else_can_keep_talking_with_her_once_she_answers_them(room: Room) -> None:
    room.voice = "other"
    room.say("Hey Thea, why is the sky blue?")
    answers(room)
    room.say("And what about at sunset?")
    assert heard(room)[1:] == [("And what about at sunset?", "other")]
    answers(room)
    room.say("I went to the store yesterday.")  # guests talking with each other
    assert len(room.sent) == 2


def test_someone_else_can_say_her_name_first_and_then_ask(room: Room) -> None:
    room.voice = "other"
    room.say("Hey Thea.")
    room.say("What is the tallest mountain?")
    assert heard(room) == [("What is the tallest mountain?", "other")]


def test_words_too_short_to_tell_are_not_taken_for_his(room: Room) -> None:
    room.knows = True
    room.say("Hey Thea, open Spotify.")
    assert heard(room) == [("open Spotify.", "unclear")]


def test_short_words_just_after_his_are_his(room: Room) -> None:
    room.knows, room.voice = True, "owner"
    room.say("Hey Thea, what's on today?")
    answers(room, 90)  # however long she takes to answer
    room.voice = None
    room.say("What about tomorrow?")
    assert [s.speaker for s in room.sent] == ["owner", None]


def test_his_short_commands_dont_need_repeating_for_a_good_while(room: Room) -> None:
    room.knows, room.voice = True, "owner"
    room.say("Hey Thea, what's on today?")
    room.voice = None
    room.quiet(110 * 60)
    room.say("Hey Thea, lights off.")
    room.quiet(121 * 60)
    room.say("Hey Thea, lights on.")
    assert [s.speaker for s in room.sent] == ["owner", None, "unclear"]


def test_her_own_talking_doesnt_stretch_how_long_short_words_are_his(room: Room) -> None:
    room.knows, room.voice = True, "owner"
    room.say("Hey Thea, what's on today?")
    room.voice = None
    for _ in range(2):
        room.quiet(61 * 60)
        answers(room)
    room.say("Hey Thea, lights off.")
    assert [s.speaker for s in room.sent] == ["owner", "unclear"]


def test_after_someone_else_short_words_are_theirs(room: Room) -> None:
    room.knows, room.voice = True, "owner"
    room.say("Hey Thea, what's on today?")
    answers(room)
    room.voice = "other"
    room.say("Hey Thea, how old is the moon?")
    answers(room)
    room.voice = None
    room.say("What about tomorrow?")
    assert [s.speaker for s in room.sent] == ["owner", "other", "unclear"]


def test_nobody_adds_to_what_another_voice_asked(room: Room) -> None:
    room.knows, room.voice = True, "other"
    room.say("Hey Thea, how old is the moon?")
    room.voice = "owner"
    room.say("Hey Thea, play some jazz.")
    room.say("And turn it up.")
    assert [(s.speaker, s.continues) for s in room.sent] == [("other", False), ("owner", False), ("owner", True)]


def test_talking_over_her_gets_nobody_past_her(room: Room) -> None:
    room.voice = "other"
    room.speaker.speaking = True
    room.say("Hey Thea, actually make it eleven.")
    assert [(s.transcript, s.speaker) for s in room.sent] == [("actually make it eleven.", "other")]


def test_what_is_read_out_to_learn_the_voice_goes_nowhere_else(room: Room) -> None:
    room.learning = True
    room.say("Hey Thea, this is my voice.")
    assert room.learned == 1 and room.sent == [] and room.noted == [] and room.speaker.chimes == []


def test_a_transcript_has_everyone_in_it(room: Room) -> None:
    room.voice, room.listener.recording = "other", True
    room.say("I think we should ship it.")
    assert room.noted == ["I think we should ship it."]


def test_awake_she_answers_his_voice_without_her_name(room: Room) -> None:
    room.voice = "owner"
    room.say("Can you open Spotify?")
    [said] = room.sent
    assert (said.transcript, said.speaker, said.uncalled) == ("Can you open Spotify?", "owner", True)
    assert said.addressed >= 0.85
    assert room.speaker.chimes == []  # she may still find it wasn't for her


def test_his_muttering_still_goes_nowhere(room: Room) -> None:
    room.voice = "owner"
    for words in ("Where did I put my keys?", "Okay cool.", "Let me just save this."):
        room.say(words)
    assert room.sent == []


def test_just_after_talking_with_her_nearly_anything_from_him_counts(room: Room) -> None:
    room.voice = "owner"
    room.speaker.speaking = True
    room.quiet(2)
    room.speaker.speaking = False
    room.quiet(25)
    room.say("The blue one, I think.")
    assert [s.transcript for s in room.sent] == ["The blue one, I think."]


def test_when_he_is_talking_with_someone_she_needs_her_name(room: Room) -> None:
    room.voice = "other"
    room.say("So how was your weekend?")
    room.voice = "owner"
    room.say("I went hiking on Sunday")
    assert room.sent == []
    room.say("Hey Thea, what's the weather?")
    assert len(room.sent) == 1


def test_in_company_what_sounds_like_a_request_is_looked_at_once_more(room: Room) -> None:
    """The other voice may only have been a video."""
    room.voice = "other"
    room.say("So how was your weekend?")
    room.voice = "owner"
    room.say("Can you tell me how far that is?")
    [said] = room.sent
    assert said.uncalled and said.addressed < 0.85 and said.company


def test_a_request_that_is_not_surely_his_is_not_just_dropped(room: Room) -> None:
    room.knows = True
    room.say("Can you tell me how far that is?")
    [said] = room.sent
    assert (said.speaker, said.uncalled, said.company) == ("unclear", True, False) and said.addressed < 0.85


def test_probably_his_is_his_while_nobody_else_is_there(room: Room) -> None:
    room.knows, room.voice = True, "likely"
    room.say("Can you open Spotify?")
    assert heard(room) == [("Can you open Spotify?", "owner")]
    room.voice = "other"
    room.say("Hey Thea, how old is the moon?")
    room.voice = "likely"
    room.quiet(60)
    room.say("Hey Thea, read my messages.")
    assert room.sent[-1].speaker == "unclear"


def test_why_something_was_let_pass_is_logged_but_not_what(room: Room, caplog: pytest.LogCaptureFixture) -> None:
    room.knows = True
    with caplog.at_level("INFO"):
        room.say("My secret is safe with you.")
    assert "let pass" in caplog.text and "secret" not in caplog.text


def test_asleep_his_voice_alone_is_not_enough(room: Room) -> None:
    room.voice, room.listener.asleep = "owner", True
    room.say("Can you open Spotify?")
    assert room.sent == []


@pytest.mark.parametrize("words", ["Stop.", "Stop talking.", "Shut up.", "Never mind."])
def test_stop_works_whenever_it_is_said(room: Room, words: str) -> None:
    room.say(words, seconds=0.6)
    assert room.commands == ["stop"]


def test_his_voice_over_hers_stops_her_whatever_he_says(room: Room) -> None:
    room.voice = "owner"
    room.speaker.speaking, room.speaker.her_words = True, "The forecast says rain until six"
    room.quiet(1)
    room.words = "The one from yesterday"
    for _ in range(round(1.6 / FRAME_S)):
        room.listener.feed(FRAME, 0.9)
    assert room.speaker.interrupted == 1


@pytest.mark.parametrize(
    ("words", "voice"), [("Yes.", "owner"), ("Yeah, go ahead.", None), ("No.", None), ("Nope.", "owner")]
)
def test_a_bare_yes_or_no_gets_through_right_after_she_asked(room: Room, words: str, voice: Who | None) -> None:
    """What she says when something needs a yes ends in a question (ADR 0025)."""
    room.knows, room.voice = True, "owner"
    room.say("Hey Thea, delete that folder for good.")
    room.speaker.speaking, room.speaker.asked_back = True, True
    room.speaker.her_words = "I need your okay. Run this command?"
    room.quiet(1)
    room.speaker.speaking = False
    room.quiet(1)
    room.voice = voice
    room.say(words)
    assert [s.transcript for s in room.sent][1:] == [words]
    assert room.sent[-1].speaker != "unclear" and not room.sent[-1].over_her


UNCLEAR = "The game starts at eight, I think"


def his(room: Room) -> None:
    room.voice, room.knows = "owner", True


def test_what_might_be_for_her_goes_along_as_unclear_and_changes_nothing_here(room: Room) -> None:
    his(room)
    room.say(UNCLEAR)
    [said] = room.sent
    assert said.uncalled and said.addressed == 0.6 and said.speaker == "owner"
    assert room.speaker.interrupted == 0 and room.speaker.chimes == []


def test_unclear_words_of_others_or_muttering_never_leave(room: Room) -> None:
    room.say(UNCLEAR)
    room.knows = True
    room.say(UNCLEAR)
    room.voice = "other"
    room.say(UNCLEAR)
    his(room)
    room.say(UNCLEAR)  # in company
    room.quiet(31)
    room.say("Where did I put my keys")
    assert room.sent == []


FOR_AN_ASSISTANT = [
    "Can you turn the lights off?",
    "What time is it?",
    "Play some music.",
    "Okay, open Spotify.",
    "What's on my calendar tomorrow?",
    "Remind me to call the bank at five.",
    "Skip this song.",
    "How's the weather looking?",
]


@pytest.mark.parametrize("words", FOR_AN_ASSISTANT)
@pytest.mark.parametrize("moment", ["on_call", "her voice isn't his yet", "his"])
def test_what_only_an_assistant_can_do_never_needs_her_name(room: Room, words: str, moment: str) -> None:
    if moment != "her voice isn't his yet":
        his(room)
    room.listener.on_call = moment == "on_call"
    room.say(words)
    [said] = room.sent
    assert said.uncalled and said.addressed >= 0.85


@pytest.mark.parametrize(
    "words", ["Can you turn left?", "Open the door!", "Play the objective.", "What are you doing?", "Did you skip it?"]
)
def test_talk_with_friends_on_a_call_stays_with_them(room: Room, words: str) -> None:
    his(room)
    room.listener.on_call = True
    room.say(words)
    room.say(UNCLEAR)
    assert room.sent == []


def test_when_asked_to_only_her_name_counts(room: Room) -> None:
    his(room)
    room.listener.name_only = True
    room.say("Can you turn the lights off?")
    room.say(UNCLEAR)
    assert room.sent == []
    room.say("Hey Thea, can you turn the lights off?")
    assert len(room.sent) == 1


def test_a_guest_still_needs_her_name(room: Room) -> None:
    room.knows, room.voice = True, "other"
    room.say("What time is it?")
    room.voice = None  # could be anyone
    room.say("What time is it?")
    assert room.sent == []


def test_she_can_say_why_she_waits_for_her_name(room: Room) -> None:
    assert room.listener.needs_name == "voice"
    room.knows = True
    assert room.listener.needs_name is None
    room.listener.on_call = True
    assert room.listener.needs_name == "call"
    room.listener.name_only = True
    assert room.listener.needs_name == "setting"


def test_she_hears_that_it_was_not_for_her(room: Room) -> None:
    his(room)
    room.say("Hey Thea, what time is it?")
    room.quiet(30)
    room.say("I wasn't talking to you")
    assert room.sent[-1].transcript == "I wasn't talking to you"


def test_her_mm_hm_does_not_come_back_as_more_of_the_request(room: Room) -> None:
    room.say("Hey Thea, look up the train times.")
    room.speaker.murmurs = ["mm hm"]
    room.say("Mm-hm.")
    assert len(room.sent) == 1
    room.say("For tomorrow morning.")
    assert room.sent[-1].continues
