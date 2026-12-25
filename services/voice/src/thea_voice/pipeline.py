"""What a room's microphone hears, and what becomes of it (docs/voice-pipeline.md, ADR 0015).

    frame -> voice detector -> Utterance -> transcript (this machine) -> "Hey THEA"? -> the agent

Only words meant for her leave this class. Everything else is dropped on the spot: not sent, stored or
logged. Meant for her is either her name, or a follow-up in the few seconds after she finishes talking.
One of Zach's phrases needs no name either, but only on its own after a quiet moment. While a transcript runs,
everything said is passed on as text, because Zach asked for that.
What starts while she's talking may be her own voice in the speakers, so then only her name counts.
"""

from __future__ import annotations

import logging
import re
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Literal, Protocol

from thea_contracts import TriggerSource, VoiceUtterance, phrase_key
from thea_voice.buffer import END_S, Audio, Utterance
from thea_voice.input.vad import FRAME_SAMPLES, SAMPLE_RATE
from thea_voice.input.wake_word import WakePhrase, only_her_name

logger = logging.getLogger(__name__)

FRAME_S = FRAME_SAMPLES / SAMPLE_RATE
FOLLOW_UP_S = 8.0  # how long after her last word the next sentence is still for her
ECHO_S = 0.4  # the room is still ringing with her voice
QUIET_S = 4.0  # a phrase without her name counts only after this much silence
FOLLOW_UP_SURE = 0.9  # no name was said, but it's an answer to something she said

_STOP = re.compile(
    r"^(?:ok(?:ay)?|please|just)?\W*(?:stop(?: it| talking)?|that'?s (?:all|it)|never ?mind|cancel(?: that)?|be quiet"
    r"|shut up|good ?bye|bye)\W*$",
    re.IGNORECASE,
)
_MUTE = re.compile(r"^(?:please\W+)?(?:stop listening|mute(?: yourself)?)\W*$", re.IGNORECASE)

# Said without her name, these are mostly for someone else, or for no one.
_GREETING = {"hello", "hi", "hey", "there", "hiya", "yo"}
_ACKNOWLEDGING = set(
    "oh ah okay ok yeah yep yes yup no nope nah sure right alright all cool nice great good wow huh hm hmm mm mmm mhm"
    " uh um thanks thank you got it fine perfect awesome".split()
)

Command = Literal["stop", "mute"]


def _passing(words: str, *, answering: bool) -> bool:
    """Words that ask nothing of her. After a question of hers, "yeah" is an answer; "hello" still isn't."""
    said = set(re.findall(r"[a-z']+", words.lower()))
    return said <= _GREETING or (not answering and said <= _GREETING | _ACKNOWLEDGING)


class Speaker(Protocol):
    @property
    def speaking(self) -> bool: ...

    @property
    def asked_back(self) -> bool: ...  # the last thing she said was a question

    def interrupt(self) -> None: ...

    def chime(self, name: str) -> None: ...

    def asked(self, at: float) -> None: ...


@dataclass
class _Heard:
    words: Future[str]
    expected: bool  # a follow-up was expected when it began
    over_her: bool  # it began while she was talking
    after_quiet: bool  # nobody had said anything for a while
    ended_at: float  # when the talking stopped, on the monotonic clock


class Listener:
    """Feed it every frame, from one thread. Transcription runs elsewhere (`submit`) and is collected here."""

    def __init__(
        self,
        *,
        room: str,
        wake: WakePhrase,
        transcribe: Callable[[Audio], str],
        speaker: Speaker,
        publish: Callable[[VoiceUtterance], None],
        command: Callable[[Command], None],
        submit: Callable[[Callable[[], str]], Future[str]],
        note: Callable[[str], None],
    ) -> None:
        self.wake = wake
        self.asleep = False
        self.phrases: frozenset[str] = frozenset()  # as phrase_key() writes them
        self.recording = False
        self._note = note
        self._last_talk = 0.0
        self._after_quiet = False
        self._room = room
        self._transcribe = transcribe
        self._speaker = speaker
        self._publish = publish
        self._command = command
        self._submit = submit
        self._now = 0.0
        self._speech = Utterance(FRAME_S)
        self._early: Future[str] | None = None
        self._waiting: deque[_Heard] = deque()
        self._open_until = 0.0
        self._her_last = -ECHO_S
        self._she_spoke = False
        self._expected = self._over_her = False

    def reset(self) -> None:
        """Forget everything half heard: the microphone was off, so nothing from before still counts."""
        self._speech = Utterance(FRAME_S)
        self._early = None
        self._waiting.clear()
        self._open_until = 0.0
        self._last_talk = self._now
        self._her_last = self._now - ECHO_S
        self._she_spoke = self._expected = self._over_her = False

    @property
    def hearing(self) -> bool:
        return self._speech.talking

    def feed(self, frame: Audio, speech: float) -> None:
        self._now += FRAME_S
        if self._speaker.speaking:
            self._she_spoke, self._her_last = True, self._now
        elif self._she_spoke:
            self._she_spoke = False
            self._open_until = self._now + FOLLOW_UP_S

        event = self._speech.push(frame, speech)
        if event == "start":
            self._over_her = self._now - self._her_last < ECHO_S
            self._expected = self._now < self._open_until
            self._after_quiet = self._now - max(self._last_talk, self._her_last) >= QUIET_S
            self._early = None
        elif event == "pause":
            self._early = self._read()  # a head start: usually this was the end
        elif event == "resume":
            self._early = None
        elif event == "end":
            words = self._early or self._read()
            self._early = None
            self._waiting.append(
                _Heard(words, self._expected, self._over_her, self._after_quiet, time.monotonic() - END_S)
            )
        if self._speech.talking:
            self._last_talk = self._now
        while self._waiting and self._waiting[0].words.done():
            self._decide(self._waiting.popleft())

    def _read(self) -> Future[str]:
        audio = self._speech.audio()
        return self._submit(lambda: self._transcribe(audio))

    def _decide(self, heard: _Heard) -> None:
        try:
            words = heard.words.result().strip()
        except Exception as err:  # one bad moment must not end the listening
            logger.warning("couldn't transcribe (%s)", type(err).__name__)
            return
        if not words or only_her_name(words):
            return
        request = self.wake.after(words)
        called = request is not None
        phrase = not called and heard.after_quiet and phrase_key(words) in self.phrases
        if not called and self.recording:
            if not heard.over_her:
                self._note(words)
            return
        if self.asleep and not request:
            return
        if not called and not phrase:
            if not heard.expected or heard.over_her or _passing(words, answering=self._speaker.asked_back):
                return
        said = request if request is not None else words
        self._speaker.interrupt()  # talking over her means she stops
        self._she_spoke = False
        if _MUTE.match(said):
            self._close("mute")
        elif _STOP.match(said):
            self._close("stop")
        elif not said:
            self._speaker.chime("wake")
            self._open_until = self._now + FOLLOW_UP_S
        else:
            if not self.asleep:
                self._speaker.chime("heard")
                self._speaker.asked(heard.ended_at)
            self._open_until = 0.0  # it opens again when she has answered
            source: Literal[TriggerSource.WAKE_WORD, TriggerSource.AMBIENT, TriggerSource.PHRASE]
            source = TriggerSource.AMBIENT
            if called or phrase:
                source = TriggerSource.WAKE_WORD if called else TriggerSource.PHRASE
            self._publish(
                VoiceUtterance(
                    source=source,
                    transcript=said,
                    room=self._room,
                    confidence=1.0,
                    addressed=FOLLOW_UP_SURE if source == TriggerSource.AMBIENT else 1.0,
                )
            )

    def _close(self, command: Command) -> None:
        self._open_until = 0.0
        self._speaker.chime("off")
        self._command(command)
