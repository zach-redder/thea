"""Wire contracts shared by THEA services.

Every message that crosses a service boundary (voice -> agent, agent -> home,
agent -> voice) is defined here once, so producers and consumers can't drift.
Timestamps are always UTC; JSON field names are snake_case.
"""

from thea_contracts.commands import (
    MAX_RECORDING_BYTES,
    SPEECH_SAMPLE_RATE,
    Command,
    DeviceCommand,
    RoomSettings,
    RoomStatus,
    SpeakCommand,
    SynthesizeCommand,
    Transcript,
)
from thea_contracts.events import PhoneContext, Trigger, TriggerSource, VisionEvent, VoiceUtterance

__all__ = [
    "MAX_RECORDING_BYTES",
    "SPEECH_SAMPLE_RATE",
    "Command",
    "DeviceCommand",
    "PhoneContext",
    "RoomSettings",
    "RoomStatus",
    "SpeakCommand",
    "SynthesizeCommand",
    "Transcript",
    "Trigger",
    "TriggerSource",
    "VisionEvent",
    "VoiceUtterance",
]
