"""Outbound commands: agent -> actuator services. Actuators reply with success/failure only."""

from typing import Annotated, Any, Literal

from pydantic import Field

from thea_contracts._base import Message


class SpeakCommand(Message):
    """Say something out loud. Handled by the voice service (POST /api/v1/speak)."""

    kind: Literal["speak"] = "speak"
    text: str
    rooms: list[str] = Field(default_factory=list)  # empty = wherever the user currently is
    voice: str | None = None  # None = thea.config.voice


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


class Transcript(Message):
    """What was said in a recording; empty when nothing was. The answer from POST /api/v1/transcribe."""

    kind: Literal["transcript"] = "transcript"
    text: str


class DeviceCommand(Message):
    """Change a device's state. Handled by the home service (POST /api/v1/commands)."""

    kind: Literal["device"] = "device"
    device: str  # environment.devices name or Home Assistant entity_id
    action: str  # e.g. "turn_on", "set_temperature"
    params: dict[str, Any] = Field(default_factory=dict)


Command = Annotated[SpeakCommand | DeviceCommand, Field(discriminator="kind")]
