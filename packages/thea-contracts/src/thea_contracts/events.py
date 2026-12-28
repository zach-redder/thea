"""Inbound events: perception services and clients -> agent (POST /api/v1/triggers)."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field

from thea_contracts._base import Message


class TriggerSource(StrEnum):
    WAKE_WORD = "wake_word"
    AMBIENT = "ambient"
    PHRASE = "phrase"  # one of Zach's phrases, said on its own
    VISION = "vision"
    PHONE = "phone"
    SCHEDULER = "scheduler"


class VoiceUtterance(Message):
    """Speech that cleared the wake-word or relevance gate. Transcript only -- never raw audio."""

    kind: Literal["voice_utterance"] = "voice_utterance"
    source: Literal[TriggerSource.WAKE_WORD, TriggerSource.AMBIENT, TriggerSource.PHRASE]
    transcript: str
    room: str | None = None
    # Zach's voice, surely someone else's, or too little to tell (ADR 0021). None: nothing to go by, because no voice
    # was learned, or a few words that can't be told apart just after Zach spoke.
    speaker: Literal["owner", "other", "unclear"] | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    # How sure the relevance filter is that this was meant for THEA (1.0 for an explicit wake word).
    addressed: float = Field(default=1.0, ge=0.0, le=1.0)
    # More of the request just before it, which she hasn't begun to answer: answer both as one.
    continues: bool = False
    # It began while she was talking, and nobody said her name: it may be her own voice, reading something out.
    over_her: bool = False
    # Zach's voice, out of the blue and without her name. It sounded meant for her; she has the last word on it.
    uncalled: bool = False
    company: bool = False  # and another voice was heard just before


class RoomActivity(Message):
    """What a room is doing right now, so every screen can show it. Voice service -> agent, on each change."""

    kind: Literal["room_activity"] = "room_activity"
    room: str = Field(max_length=80)
    state: Literal["idle", "listening", "hearing", "speaking"]


class VisionEvent(Message):
    """Something changed in front of the camera (ADR 0035). A label, never a picture."""

    kind: Literal["vision_event"] = "vision_event"
    source: Literal[TriggerSource.VISION] = TriggerSource.VISION
    # Someone came or left, more than one person or one again, other clothes, something new in hand, got up or sat down.
    label: Literal["came", "left", "company", "alone", "changed", "holding", "moved"]
    holding: list[str] = Field(default_factory=list, max_length=8)


class PhoneContext(Message):
    """Context the phone pushes on events (arriving home, focus mode changed), not continuously.

    Locations are named places resolved on the phone (geofences), never raw coordinates, so the
    agent only learns what it needs.
    """

    kind: Literal["phone_context"] = "phone_context"
    source: Literal[TriggerSource.PHONE] = TriggerSource.PHONE
    place: str | None = Field(default=None, max_length=80)  # "home", "gym", "work", or None when between places
    movement: Literal["arriving", "leaving", "stationary", "walking", "driving"] | None = None
    battery_percent: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    focus_mode: str | None = Field(default=None, max_length=80)  # "sleep", "work", "do_not_disturb", ...
    now_playing: str | None = Field(default=None, max_length=200)


Trigger = Annotated[VoiceUtterance | VisionEvent | PhoneContext, Field(discriminator="kind")]
