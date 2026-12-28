"""Between the agent and the camera (services/vision, ADR 0035). Labels come by themselves, a picture only if asked."""

from typing import Literal

from pydantic import Field

from thea_contracts._base import Message

LEASE_S = 150.0


class EyesCommand(Message):
    """Watch, or don't. Agent -> vision, POST /api/v1/eyes, at least every minute.

    Without word from the agent the camera goes off by itself: nobody would be there to switch it off."""

    kind: Literal["eyes"] = "eyes"
    watch: bool


class EyesStatus(Message):
    kind: Literal["eyes_status"] = "eyes_status"
    watching: bool = False
    problem: str | None = None  # why it isn't, when it should be; safe to show
    present: bool = False
    company: bool = False  # more than one person, now or a moment ago


class Still(Message):
    """One picture, of the one person who's there. Vision -> agent, answer to POST /api/v1/look. Never stored."""

    kind: Literal["still"] = "still"
    image: str = Field(repr=False)  # base64 JPEG
    holding: list[str] = Field(default_factory=list)
