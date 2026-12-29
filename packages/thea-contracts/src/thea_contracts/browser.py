"""Between the agent and the browser extension (apps/browser), over its own WebSocket: /api/v1/browser.

The extension dials out and says which page is in front, only while a focus session is on (ADR 0037). The agent
says what to do with it; the extension does nothing else to a page than put the task list in its place, and reads
one only when it's asked to.
apps/browser/background.js mirrors this.
"""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from thea_contracts._base import Message


class BrowserPage(Message):
    """The page in front. No address: no browser window is, or it's a private one."""

    kind: Literal["browser_page"] = "browser_page"
    tab: int = 0
    url: str = Field(default="", max_length=4000)
    title: str = Field(default="", max_length=500)


class BrowserFine(Message):
    """He brought a page back, so it belongs after all."""

    kind: Literal["browser_fine"] = "browser_fine"
    url: str = Field(max_length=4000)
    title: str = Field(default="", max_length=500)
    whole_site: bool = False


class BrowserDone(Message):
    """He checked a task off on the page she put there."""

    kind: Literal["browser_done"] = "browser_done"
    task_id: int


class BrowserEnd(Message):
    """He ended the session there."""

    kind: Literal["browser_end"] = "browser_end"


class BrowserTask(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    title: str
    due_on: date | None = None
    late: bool = False


class BrowserFocus(Message):
    """Whether a session is on, and what it's about. Sent on connecting and whenever that changes."""

    kind: Literal["browser_focus"] = "browser_focus"
    on: bool
    tasks: list[BrowserTask] = Field(default_factory=list)  # of the session, still to do
    others: list[BrowserTask] = Field(default_factory=list)  # what else is for today
    until: datetime | None = None
    hardcore: bool = False  # he can't end it there

    def says(self, other: "BrowserFocus") -> bool:
        """The same as the other, whenever each was made."""
        own = {"id", "created_at"}
        return self.model_dump(exclude=own) == other.model_dump(exclude=own)


class BrowserCover(Message):
    """Put the task list in this tab, if it still shows that page."""

    kind: Literal["browser_cover"] = "browser_cover"
    tab: int
    url: str
    title: str
    why: str


class BrowserOpen(Message):
    """Have these pages open, the first one in front. What's open already isn't opened again."""

    kind: Literal["browser_open"] = "browser_open"
    urls: list[str] = Field(min_length=1, max_length=10)


class BrowserRead(Message):
    """What does the page in front say? Only the browser he's in has one."""

    kind: Literal["browser_read"] = "browser_read"


class BrowserText(Message):
    """The answer. Empty: no page in front, a private window, one with a password field, or one that can't be read."""

    kind: Literal["browser_text"] = "browser_text"
    asked: UUID  # the id of the BrowserRead
    url: str = Field(default="", max_length=4000)
    title: str = Field(default="", max_length=500)
    text: str = Field(default="", max_length=20_000)


FromBrowser = Annotated[BrowserPage | BrowserFine | BrowserDone | BrowserEnd | BrowserText, Field(discriminator="kind")]
ToBrowser = BrowserFocus | BrowserCover | BrowserOpen | BrowserRead
