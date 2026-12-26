"""Outbound commands: agent -> actuator services. Actuators reply with success/failure only."""

import re
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, Field

from thea_contracts._base import Message

# How a sentence is said: a joke with a straight face, kindly, quietly (late, or something tender), or without
# losing time. The voice service knows what that sounds like.
Delivery = Literal["dry", "warm", "soft", "quick"]


class SpeakCommand(Message):
    """Say something out loud. Handled by the voice service (POST /api/v1/speak)."""

    kind: Literal["speak"] = "speak"
    text: str
    rooms: list[str] = Field(default_factory=list)  # empty = wherever the user currently is
    voice: str | None = None  # None = thea.config.voice
    # Sentences of one reply share this. Once someone interrupts it, the rest are refused (409).
    reply_id: str | None = Field(default=None, max_length=64)
    previous_text: str | None = None  # the sentence before, so the intonation carries on
    delivery: Delivery | None = None
    # "Mm-hm" while the answer is being thought up. Kept once made, and it doesn't count as her talking.
    reaction: bool = False


class SpeakResult(Message):
    """The sentence is queued, and begins this many seconds from now (0: it already has)."""

    kind: Literal["speak_result"] = "speak_result"
    starts_in: float = 0.0


class RoomSettings(Message):
    """What the voice service needs to know to listen in a room. Agent, GET /api/v1/voice/room."""

    kind: Literal["room_settings"] = "room_settings"
    listening: bool  # the one switch for every room microphone (thea.config.is_listening)
    wake_word: str | None = None
    asleep: bool = False  # only her name counts, and nothing chimes: the agent decides if it was "wake up"
    phrases: list[str] = Field(default_factory=list)  # as phrase_key() writes them; these need no name
    name_only: bool = False  # out of the blue only her name counts, however much it sounds meant for her
    recording: bool = (
        False  # a transcript is running: send every sentence, the PC's sound too (POST /api/v1/transcripts/lines)
    )


class TranscriptLine(Message):
    """A sentence heard while a transcript runs. Voice service -> agent. Text, never audio."""

    kind: Literal["transcript_line"] = "transcript_line"
    text: str = Field(min_length=1, max_length=4000)
    at: AwareDatetime  # when it ended; lines may arrive out of order
    source: Literal["room", "computer"] = "room"  # a microphone, or what the PC was playing (a call, a video)


def phrase_key(words: str) -> str:
    """What was said, without the parts that don't matter: "Movie time!" and "movie  time" are the same phrase."""
    return " ".join(re.findall(r"[\w']+", words.replace("\u2019", "'").casefold()))


class RoomStatus(Message):
    """How the room microphone is doing. Voice service, GET /api/v1/room."""

    kind: Literal["room_status"] = "room_status"
    room: str | None = None  # None: this computer isn't set up as a room
    listening: bool = False
    problem: str | None = None  # why it isn't, when it should be; safe to show
    # Why most sentences need her name first: he wants it so, another program has the microphone, or she doesn't know
    # his voice. None: she goes by his voice.
    needs_name: Literal["setting", "call", "voice"] | None = None
    call: str | None = None  # the program that has the microphone


class VoicePrint(Message):
    """Whether the room knows Zach's voice, or how far it is with learning it. Voice service, GET /api/v1/voiceprint."""

    kind: Literal["voice_print"] = "voice_print"
    available: bool = False  # the computer with the microphone can tell voices apart
    known: bool = False
    learning: bool = False
    seconds: float = 0.0  # of speech heard so far, out of `needed`
    needed: float = 0.0
    problem: str | None = None  # safe to show


class VoicePrintCommand(Message):
    """Voice service, POST /api/v1/voiceprint. Learning keeps the old voice until it's done."""

    kind: Literal["voice_print_command"] = "voice_print_command"
    do: Literal["learn", "cancel", "forget"]


# What /api/v1/synthesize streams back: raw 16-bit little-endian mono samples at this rate.
SPEECH_SAMPLE_RATE = 24_000
# The longest recording one push-to-talk may send, on both hops (about ten minutes of Opus).
MAX_RECORDING_BYTES = 10 * 1024 * 1024


class SynthesizeCommand(Message):
    """Turn one sentence into audio for a client to play. Voice service, POST /api/v1/synthesize."""

    kind: Literal["synthesize"] = "synthesize"
    text: str = Field(min_length=1, max_length=2000)
    voice: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")  # it becomes part of a URL
    previous_text: str | None = None  # what she just said, so the intonation carries on
    delivery: Delivery | None = None
    reaction: bool = False  # as in SpeakCommand


class Transcript(Message):
    """What was said in a recording; empty when nothing was. The answer from POST /api/v1/transcribe."""

    kind: Literal["transcript"] = "transcript"
    text: str
    # How much it sounds like it was said to THEA. Matters when someone talks while she does.
    addressed: float = Field(default=1.0, ge=0.0, le=1.0)


class DeviceCommand(Message):
    """Change a device's state. Handled by the home service (POST /api/v1/commands)."""

    kind: Literal["device"] = "device"
    device: str  # environment.devices name or Home Assistant entity_id
    action: str  # e.g. "turn_on", "set_temperature"
    params: dict[str, Any] = Field(default_factory=dict)


Command = Annotated[SpeakCommand | DeviceCommand, Field(discriminator="kind")]
