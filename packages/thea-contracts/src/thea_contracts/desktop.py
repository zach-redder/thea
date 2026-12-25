"""Between the agent and the desktop app (apps/desktop), over the app's own WebSocket: /api/v1/desktop.

The app dials out, so the PC accepts no connections. The agent asks; the app checks each request. Harmless
things it does by itself; anything else it shows Zach word for word, in its own window, and does only on a
yes. apps/desktop/bridge/src/protocol.rs mirrors this.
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
    SCREENSHOT = "screenshot"  # {}
    COMMAND = "command"  # {command, folder?}
    INPUT = "input"  # {steps: [...]}, in the pixels of the last screenshot
    CODE = "code"  # {folder, task}: a Claude Code session, reported when it ends


class DesktopHello(Message):
    """First message from the app: what this PC lets her ask for. Empty: connected, but no access."""

    kind: Literal["desktop_hello"] = "desktop_hello"
    computer: str = Field(max_length=100)
    actions: list[DesktopAction] = Field(default_factory=list)


class DesktopRequest(Message):
    """Agent -> app. The app decides whether it's harmless enough to do without asking Zach (ADR 0017)."""

    kind: Literal["desktop_request"] = "desktop_request"
    action: DesktopAction
    arguments: dict[str, Any] = Field(default_factory=dict)
    # This turn has read text other people wrote, so ask even about what usually needs no question.
    careful: bool = True


class DesktopCancel(Message):
    """Agent -> app: he hit stop, or took too long. Take the question away, and stop it if it's running."""

    kind: Literal["desktop_cancel"] = "desktop_cancel"
    request_id: UUID


class DesktopNote(Message):
    """Agent -> app: show a native notification."""

    kind: Literal["desktop_note"] = "desktop_note"
    title: str
    body: str


class DesktopResult(Message):
    """App -> agent: how a request ended."""

    kind: Literal["desktop_result"] = "desktop_result"
    request_id: UUID
    status: Literal["done", "denied", "timeout", "error"]
    asked: bool = True  # False: harmless, so the app did it without a question
    output: str = Field(default="", max_length=20_000)
    image: str | None = Field(default=None, max_length=MAX_IMAGE_CHARS)  # base64 JPEG


class DesktopReport(Message):
    """App -> agent: something started earlier has finished (a Claude Code session)."""

    kind: Literal["desktop_report"] = "desktop_report"
    request_id: UUID
    ok: bool
    output: str = Field(default="", max_length=20_000)


FromDesktop = Annotated[DesktopHello | DesktopResult | DesktopReport, Field(discriminator="kind")]
ToDesktop = DesktopRequest | DesktopCancel | DesktopNote
