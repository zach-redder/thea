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
    TranscriptLine,
    VoicePrint,
    VoicePrintCommand,
    phrase_key,
)
from thea_contracts.desktop import (
    Caution,
    DesktopAction,
    DesktopAnswer,
    DesktopAsking,
    DesktopCancel,
    DesktopFocus,
    DesktopHello,
    DesktopNote,
    DesktopReport,
    DesktopRequest,
    DesktopResult,
    FromDesktop,
    ToDesktop,
)
from thea_contracts.events import PhoneContext, RoomActivity, Trigger, TriggerSource, VisionEvent, VoiceUtterance

__all__ = [
    "Caution",
    "MAX_RECORDING_BYTES",
    "SPEECH_SAMPLE_RATE",
    "Command",
    "DesktopAction",
    "DesktopAnswer",
    "DesktopAsking",
    "DesktopCancel",
    "DesktopFocus",
    "DesktopHello",
    "DesktopNote",
    "DesktopReport",
    "DesktopRequest",
    "DesktopResult",
    "DeviceCommand",
    "FromDesktop",
    "PhoneContext",
    "RoomActivity",
    "RoomSettings",
    "RoomStatus",
    "SpeakCommand",
    "SynthesizeCommand",
    "ToDesktop",
    "Transcript",
    "TranscriptLine",
    "Trigger",
    "TriggerSource",
    "VisionEvent",
    "VoicePrint",
    "VoicePrintCommand",
    "VoiceUtterance",
    "phrase_key",
]
