"""What a room's microphone hears, and what becomes of it (docs/voice-pipeline.md, ADR 0015).

    frame -> voice detector -> Utterance -> transcript (this machine) -> "Hey THEA"? -> the agent

Only words meant for her leave this class. Everything else is dropped on the spot: not sent, stored or
logged. Meant for her is:
- her name, or a follow-up in the few seconds after she finishes talking;
- what only an assistant can do ("what's on my calendar"), on a call too;
- once Zach's voice is learned, and nobody else is there or on a call: that voice saying something that sounds meant
  for her, or might be (the agent then looks at it once more, ADR 0028);
- what clearly sounds like a request, although it isn't surely his voice or someone else was just talking: the agent
  looks at that once more too, because silence is worse than a "who was that?" (ADR 0034);
- "stop", whenever it's said;
- one of Zach's phrases, but only on its own after a quiet moment.
While a transcript runs, everything said is passed on as text, because Zach asked for that.
What starts while she's talking may be her own voice in the speakers, or muttering: it stops her only when it
isn't her words and clearly speaks to her (input/relevance_filter.py).
Once Zach's voice is learned, someone else has to say her name, except to make her stop or while she's talking
with them. Whose voice it was goes along, and the agent answers anyone but Zach without anything of his (ADR 0021).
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
from thea_voice.buffer import Audio, Utterance
from thea_voice.input.relevance_filter import DIRECT, addressed, for_an_assistant
from thea_voice.input.sentence import patience
from thea_voice.input.vad import FRAME_SAMPLES, SAMPLE_RATE
from thea_voice.input.voiceprint import Who
from thea_voice.input.wake_word import WakePhrase, only_her_name

logger = logging.getLogger(__name__)

FRAME_S = FRAME_SAMPLES / SAMPLE_RATE
FOLLOW_UP_S = 12.0  # how long after her last word the next sentence is still for her
ECHO_S = 0.4  # the room is still ringing with her voice
QUIET_S = 4.0  # a phrase without her name counts only after this much silence
FOLLOW_UP_SURE = 0.9  # no name was said, but it's an answer to something she said
UNCALLED_SURE = 0.87  # it's Zach, it sounds meant for her, but nobody said so
WARM_S = 60.0  # this long after talking with her, what he says is probably still for her
HIS_S = 2 * 3600.0  # this long after his voice was recognized, words too short to tell are his too, unless others talk
COMPANY_S = 30.0  # someone else spoke this recently: he's probably talking with them
ALONE_S = 10 * 60.0  # nobody else for this long, so a voice that's probably his is his
LOOK_AGAIN = 0.79  # clear enough as a request, but not who it's from or for: the agent decides
CONTINUE_S = 6.0  # how long after a request more of it may follow, if she hasn't begun to answer
PEEK_S = 0.5  # how often to look at what's being said over her
FOR_HER, CLEARLY_FOR_HER = 0.5, 0.8  # how sure to be: when it's their turn, and when it's hers

_STOP = re.compile(
    r"^(?:ok(?:ay)?|please|just)?\W*(?:stop(?: it| talking)?|that'?s (?:all|it)|never ?mind|cancel(?: that)?|be quiet"
    r"|shut up|good ?bye|bye)\W*$",
    re.IGNORECASE,
)
# These mean her whenever they're said, on their own.
_HALT = re.compile(
    r"^(?:ok(?:ay)?|please|just|no)?\W*(?:stop(?: it| talking)?|never ?mind|cancel(?: that)?|be quiet|shut up)\W*$",
    re.IGNORECASE,
)
_MUTE = re.compile(r"^(?:please\W+)?(?:stop listening|mute(?: yourself)?)\W*$", re.IGNORECASE)

Command = Literal["stop", "mute"]
Speaking = Literal["owner", "other", "unclear"]
Doing = Literal["idle", "listening", "hearing", "speaking"]


class Speaker(Protocol):
    @property
    def speaking(self) -> bool: ...

    @property
    def asked_back(self) -> bool: ...  # the last thing she said was a question

    @property
    def her_words(self) -> str: ...  # what she has said lately

    def interrupt(self) -> None: ...

    def chime(self, name: str) -> None: ...

    def asked(self, at: float) -> None: ...

    def murmured(self, words: str) -> bool: ...  # it's only her "mm-hm" coming back


@dataclass
class _Heard:
    words: Future[str]
    voice: Future[Who | None]
    expected: bool  # a follow-up was expected when it began
    over_her: bool  # it began while she was talking
    broke_in: bool  # and she stopped for it
    continues: bool  # it adds to a request she hasn't begun to answer
    after_quiet: bool  # nobody had said anything for a while
    ended_at: float  # when the talking stopped, on the monotonic clock


def _cant_tell(audio: Audio) -> Future[Who | None]:
    nobody: Future[Who | None] = Future()
    nobody.set_result(None)
    return nobody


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
        activity: Callable[[Doing], None] = lambda doing: None,
        identify: Callable[[Audio], Future[Who | None]] | None = None,
        learn: Callable[[Audio], bool] = lambda audio: False,
        knows: Callable[[], bool] = lambda: False,
    ) -> None:
        """`learn` takes what's read out while she learns a voice, and then it's for nothing else.
        `knows`: whether there's a voice to compare with."""
        self._knows = knows
        self.wake = wake
        self.asleep = False
        self.phrases: frozenset[str] = frozenset()  # as phrase_key() writes them
        self.recording = False
        self.on_call = False  # another program has the microphone: he's probably talking with someone there
        self.name_only = False  # he wants it that way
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
        self._identify = identify or _cant_tell
        self._learn = learn
        self._voice: Future[Who | None] | None = None
        self._waiting: deque[_Heard] = deque()
        self._open_until = 0.0
        self._her_last = -ECHO_S
        self._she_spoke = False
        self._expected = self._over_her = self._broke_in = self._continues = False
        self._continue_until = 0.0
        self._peek: Future[str] | None = None
        self._peek_voice: Future[Who | None] | None = None
        self._next_peek = 0.0
        self._warm_until = self._company_until = self._his_until = 0.0
        self._other_last = -ALONE_S
        self._guest = False  # she's talking with someone who isn't surely Zach
        self._activity = activity
        self._doing: Doing = "idle"
        self._floor_wanted = False

    def open_floor(self) -> None:
        """As if someone had just called her. Safe from any thread."""
        self._floor_wanted = True

    def reset(self) -> None:
        """Forget everything half heard: the microphone was off, so nothing from before still counts."""
        self._speech = Utterance(FRAME_S)
        self._early = self._voice = None
        self._waiting.clear()
        self._open_until = 0.0
        self._last_talk = self._now
        self._her_last = self._now - ECHO_S
        self._she_spoke = self._expected = self._over_her = self._broke_in = self._continues = False
        self._continue_until = self._warm_until = self._company_until = self._his_until = 0.0
        self._guest = False
        self._peek = None
        self._tell()

    @property
    def needs_name(self) -> Literal["setting", "call", "voice"] | None:
        """Why most of what he says needs her name first, to show him."""
        if self.name_only:
            return "setting"
        if self.on_call:
            return "call"
        return None if self._knows() else "voice"

    @property
    def hearing(self) -> bool:
        return self._speech.talking

    def feed(self, frame: Audio, speech: float) -> None:
        self._now += FRAME_S
        if self._floor_wanted:
            self._floor_wanted = False
            self._speaker.interrupt()
            self._she_spoke = False
            self._guest = False
            self._his_until = self._now + HIS_S  # the app is his
            self._open("wake")
        if self._speaker.speaking:
            self._she_spoke, self._her_last = True, self._now
            self._continue_until = 0.0
            self._warm_until = self._now + WARM_S
        elif self._she_spoke:
            self._she_spoke = False
            self._open_until = self._now + FOLLOW_UP_S

        event = self._speech.push(frame, speech)
        if event == "start":
            self._over_her = self._now - self._her_last < ECHO_S
            self._broke_in = False
            self._expected = self._now < self._open_until
            self._continues = self._now < self._continue_until
            self._after_quiet = self._now - max(self._last_talk, self._her_last) >= QUIET_S
            self._early = self._voice = self._peek = None
            self._next_peek = PEEK_S
        elif event == "pause":
            self._early = self._read()  # a head start: usually this was the end
            self._voice = self._identify(self._speech.audio())
        elif event == "resume":
            self._early = self._voice = None
        elif event == "end" and not self._over_her and self._learn(self._speech.audio()):
            self._early = self._voice = None
        elif event == "end":
            words, voice = self._early or self._read(), self._voice or self._identify(self._speech.audio())
            self._early = self._voice = None
            self._waiting.append(
                _Heard(
                    words,
                    voice,
                    self._expected,
                    self._over_her,
                    self._broke_in,
                    self._continues,
                    self._after_quiet,
                    time.monotonic() - self._speech.quiet_s,
                )
            )
        if self._speech.talking:
            self._last_talk = self._now
            self._speech.patience_s = patience(self._known(self._early))
            if self._over_her and not self._broke_in:
                self._listen_over_her()
        while self._waiting and self._waiting[0].words.done() and self._waiting[0].voice.done():
            self._decide(self._waiting.popleft())
        self._tell()

    @staticmethod
    def _known(words: Future[str] | None) -> str | None:
        return words.result() if words is not None and words.done() and words.exception() is None else None

    def _listen_over_her(self) -> None:
        """Someone talks while she does. If it's to her she stops now, not when their sentence is over."""
        if self._peek is None:
            if self._speech.length_s >= self._next_peek:
                self._next_peek = self._speech.length_s + PEEK_S
                self._peek, self._peek_voice = self._read(), self._identify(self._speech.audio())
            return
        voice = self._peek_voice
        if not self._peek.done() or voice is None or not voice.done():
            return
        words, self._peek = self._known(self._peek), None
        his = voice.exception() is None and voice.result() == "owner"
        enough = FOR_HER if his else CLEARLY_FOR_HER
        if words and (self.wake.after(words) is not None or self._sure(words, over_her=True) >= enough):
            self._broke_in = True
            self._speaker.interrupt()
            self._she_spoke = False

    def _sure(self, words: str, *, over_her: bool) -> float:
        speaker = self._speaker
        return addressed(words, her_words=speaker.her_words, asked_back=speaker.asked_back, over_her=over_her)

    def _tell(self) -> None:
        theirs = self._expected or self._continues or self._broke_in
        doing: Doing = "idle"
        if self.asleep:
            pass
        elif self._speaker.speaking:
            doing = "speaking"
        elif (self._speech.talking and theirs) or any(h.expected or h.broke_in for h in self._waiting):
            doing = "hearing"
        elif self._now < self._open_until:
            doing = "listening"
        if doing != self._doing:
            self._doing = doing
            self._activity(doing)

    def _open(self, chime: str) -> None:
        self._speaker.chime(chime)
        self._open_until = self._now + FOLLOW_UP_S

    def _read(self) -> Future[str]:
        audio = self._speech.audio()
        return self._submit(lambda: self._transcribe(audio))

    def _decide(self, heard: _Heard) -> None:
        try:
            words = heard.words.result().strip()
        except Exception as err:  # one bad moment must not end the listening
            logger.warning("couldn't transcribe (%s)", type(err).__name__)
            return
        if not words or only_her_name(words) or self._speaker.murmured(words):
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
        who = self._whose(heard)
        guest = who in ("other", "unclear")
        continues = heard.continues and guest == self._guest  # nobody adds to what another voice asked
        theirs = heard.broke_in or continues or (heard.expected and not heard.over_her)
        if who == "other" and not called and not (self._guest and theirs) and not _STOP.match(words):
            self._let_pass("another voice")
            return
        uncalled = False
        if not called and not phrase and not (_HALT.match(words) and who != "other"):
            uncalled = not theirs and not heard.over_her
            sure = self._sure(words, over_her=heard.over_her)
            if uncalled:
                if self._only_hers(who, words):
                    sure = DIRECT
                elif not self._his_to_her(who, sure):
                    if not self._worth_a_look(who, sure):
                        self._let_pass(self._why(who, sure))
                        return
                    self._send(words, TriggerSource.AMBIENT, who, addressed=min(sure, LOOK_AGAIN), uncalled=True)
                    return
                if sure < CLEARLY_FOR_HER and self._now >= self._warm_until:
                    # Nothing changes here: the agent looks at it first, and most of it isn't for her.
                    self._send(words, TriggerSource.AMBIENT, who, addressed=sure, uncalled=True)
                    return
            elif guest and not self._speaker.asked_back:  # guests also talk with each other
                if sure < CLEARLY_FOR_HER:
                    self._let_pass("not clearly for her")
                    return
            elif sure < (FOR_HER if theirs or who == "owner" else CLEARLY_FOR_HER):
                self._let_pass("her own echo or muttering")
                return
        self._guest = guest
        said = request if request is not None else words
        self._speaker.interrupt()  # talking over her means she stops
        self._she_spoke = False
        if _MUTE.match(said):
            self._close("mute")
        elif _STOP.match(said):
            self._close("stop")
        elif not said:
            self._open("wake")
        else:
            self._warm_until = self._now + WARM_S
            if not self.asleep and not uncalled:
                self._speaker.chime("heard")
            if not self.asleep:
                self._speaker.asked(heard.ended_at)
            self._open_until = 0.0  # it opens again when she has answered
            self._continue_until = self._now + CONTINUE_S
            source: Literal[TriggerSource.WAKE_WORD, TriggerSource.AMBIENT, TriggerSource.PHRASE]
            source = TriggerSource.AMBIENT
            if called or phrase:
                source = TriggerSource.WAKE_WORD if called else TriggerSource.PHRASE
            self._send(
                said,
                source,
                who,
                continues=continues,
                over_her=heard.over_her and not called,
                addressed=UNCALLED_SURE if uncalled else FOLLOW_UP_SURE if source == TriggerSource.AMBIENT else 1.0,
                uncalled=uncalled,
            )

    def _send(
        self,
        words: str,
        source: Literal[TriggerSource.WAKE_WORD, TriggerSource.AMBIENT, TriggerSource.PHRASE],
        who: Speaking | None,
        *,
        addressed: float,
        uncalled: bool,
        continues: bool = False,
        over_her: bool = False,
    ) -> None:
        self._publish(
            VoiceUtterance(
                source=source,
                transcript=words,
                room=self._room,
                speaker=who,
                confidence=1.0,
                continues=continues,
                over_her=over_her,
                addressed=addressed,
                uncalled=uncalled,
                company=uncalled and self._now < self._company_until,
            )
        )

    @staticmethod
    def _let_pass(why: str) -> None:
        """Why, never what: being ignored without a trace can't be looked into."""
        logger.info("let pass: %s", why)

    def _why(self, who: Speaking | None, sure: float) -> str:
        if self.name_only:
            return "she only answers to her name"
        if self.on_call:
            return "on a call"
        if sure < FOR_HER:
            return "muttering"
        if self._now < self._company_until:
            return "someone else was talking"
        return "not surely Zach's voice" if who != "owner" else "not clearly for her"

    def _worth_a_look(self, who: Speaking | None, sure: float) -> bool:
        """It sounds like a request, only it isn't clear from whom, or for whom."""
        if self.on_call or self.name_only or sure < CLEARLY_FOR_HER:
            return False
        if self._now < self._company_until:
            return who == "owner"
        return who == "unclear"

    def _only_hers(self, who: Speaking | None, words: str) -> bool:
        """Something only she can do. On a call, or before she knows his voice, she needn't be called for it."""
        if self.name_only or (who is None and self._now < self._company_until):
            return False
        return who in ("owner", None) and for_an_assistant(words)

    def _his_to_her(self, who: Speaking | None, sure: float) -> bool:
        """Said out of the blue, without her name. While she's awake, his voice is enough if it sounds like it's
        for her, unless he's in company or on a call. Too short to know the voice: only while they were just
        talking. What only might be for her goes along too, marked as that."""
        if self._now < self._company_until or self.on_call or self.name_only:
            return False
        warm = self._now < self._warm_until
        if who == "owner":
            return sure >= FOR_HER
        return who is None and warm and sure >= CLEARLY_FOR_HER

    def _whose(self, heard: _Heard) -> Speaking | None:
        who: Who | None = None
        try:
            who = heard.voice.result()
        except Exception as err:
            logger.warning("couldn't tell whose voice it was (%s)", type(err).__name__)
        if who == "likely":
            who = "owner" if self._now - self._other_last >= ALONE_S else None
        if who == "owner":
            self._his_until = self._now + HIS_S
        elif who == "other":
            self._other_last = self._now
            self._his_until = 0.0
            self._company_until = self._now + COMPANY_S
        elif self._knows() and self._now >= self._his_until:
            return "unclear"
        return who

    def _close(self, command: Command) -> None:
        self._open_until = self._continue_until = 0.0
        self._speaker.chime("off")
        self._command(command)
