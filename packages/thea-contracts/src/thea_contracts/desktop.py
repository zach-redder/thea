"""Between the agent and the desktop app (apps/desktop), over the app's own WebSocket: /api/v1/desktop.

The app dials out, so the PC accepts no connections. The agent asks; the app checks each request. What's easy
to take back it does by itself; anything else it shows Zach word for word, in its own window, and does only
on a yes, clicked there or said to her (ADR 0025). apps/desktop/bridge/src/protocol.rs mirrors this.
"""

from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field

from thea_contracts._base import Message

# A screenshot is the biggest thing that travels: JPEG, base64. Comfortably under the socket's 16 MB.
MAX_IMAGE_CHARS = 6_000_000


class DesktopAction(StrEnum):
    OPEN = "open"  # {kind: file|app|url, target}
    READ = "read"  # {what: clipboard|active_window}
    SCREENSHOT = "screenshot"  # {screen?, near?: "pointer"|"front"}, 1 is the main one; "front" is her own quiet look
    COMMAND = "command"  # {command, folder?}
    INPUT = "input"  # {steps: [...]}, in the pixels of the last screenshot
    CODE = "code"  # {folder, task}: a Claude Code session, reported when it ends
    # {do: list|search|read|write|append|move|copy|new_folder|trash, path?, to?, name?, text?, from_line?}
    FILES = "files"
    WINDOWS = "windows"  # {do: list|clear|restore|focus|minimize|maximize|close, window?}


class Caution(StrEnum):
    """What she has read this turn that could have been written to steer her. The app asks more, the higher."""

    NONE = "none"
    SCREEN = "screen"  # what was on this PC's screen or in its files
    OUTSIDE = "outside"  # mail, web pages, messages, or words that may not be Zach's


class DesktopHello(Message):
    """First message from the app: what this PC lets her ask for. Empty: connected, but no access."""

    kind: Literal["desktop_hello"] = "desktop_hello"
    computer: str = Field(max_length=100)
    actions: list[DesktopAction] = Field(default_factory=list)


class DesktopRequest(Message):
    """Agent -> app. The app decides whether to ask Zach first (ADR 0025)."""

    kind: Literal["desktop_request"] = "desktop_request"
    action: DesktopAction
    arguments: dict[str, Any] = Field(default_factory=dict)
    caution: Caution = Caution.OUTSIDE


class DesktopCancel(Message):
    """Agent -> app: he hit stop, or took too long. Take the question away, and stop it if it's running."""

    kind: Literal["desktop_cancel"] = "desktop_cancel"
    request_id: UUID


class DesktopAnswer(Message):
    """Agent -> app: what Zach said to the question on screen, instead of clicking."""

    kind: Literal["desktop_answer"] = "desktop_answer"
    request_id: UUID
    yes: bool


class DesktopNote(Message):
    """Agent -> app: show this on the PC, as a hologram or a native notification."""

    kind: Literal["desktop_note"] = "desktop_note"
    title: str
    body: str
    tag: str = "thea"  # what it's about, by how it begins: reminder-, soon-, go-, approval-, helper...


class DesktopAsking(Message):
    """App -> agent: this request is on screen as a question now."""

    kind: Literal["desktop_asking"] = "desktop_asking"
    request_id: UUID
    title: str = Field(max_length=200)  # "Run this command?"


class DesktopResult(Message):
    """App -> agent: how a request ended."""

    kind: Literal["desktop_result"] = "desktop_result"
    request_id: UUID
    status: Literal["done", "denied", "timeout", "error"]
    asked: bool = True  # False: the app did it without a question
    output: str = Field(default="", max_length=20_000)
    image: str | None = Field(default=None, max_length=MAX_IMAGE_CHARS)  # base64 JPEG


class DesktopReport(Message):
    """App -> agent: something started earlier has finished (a Claude Code session)."""

    kind: Literal["desktop_report"] = "desktop_report"
    request_id: UUID
    ok: bool
    output: str = Field(default="", max_length=20_000)


class DesktopFocus(Message):
    """App -> agent: what Zach is in now, so she can say something about it unasked (docs/desktop.md).

    Sent when it changes. Empty: he's away, or it's something the app keeps to itself.
    """

    kind: Literal["desktop_focus"] = "desktop_focus"
    app: str = Field(default="", max_length=100)
    title: str = Field(default="", max_length=300)
    game: bool = False  # by where the program is installed; the path itself stays on the PC


FromDesktop = Annotated[
    DesktopHello | DesktopAsking | DesktopResult | DesktopReport | DesktopFocus, Field(discriminator="kind")
]
ToDesktop = DesktopRequest | DesktopCancel | DesktopAnswer | DesktopNote
