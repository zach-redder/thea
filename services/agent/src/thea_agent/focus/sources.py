"""Where tasks are found: Notion, GitHub, mail, Obsidian notes, and the page he has open. finding.py does the rest."""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, datetime, timedelta
from pathlib import PureWindowsPath
from typing import Any, Protocol

from thea_agent.focus.finding import Found, Haul, Reader, day_of
from thea_agent.focus.relevance import BROWSERS, program_of, site_of
from thea_agent.focus.tasks import TaskBook
from thea_agent.integrations.gmail import gist
from thea_agent.integrations.notion import title_of
from thea_agent.runtime.companion import Seen
from thea_agent.runtime.preparing import Link
from thea_agent.tools.registry import ToolFailure
from thea_contracts import BrowserText, Caution, DesktopAction

QUARTER = timedelta(minutes=15)
LIVE = timedelta(days=30)  # what nobody has touched for longer is history, not a task
Allowed = Callable[[], Awaitable[bool]]


def _digest(text: str) -> str:
    return hashlib.sha256(" ".join(text.casefold().split()).encode()).hexdigest()[:16]


def _live(node: dict[str, Any], touched: str, now: datetime) -> bool:
    return now - datetime.fromisoformat(str(node[touched])) <= LIVE


# --- checkboxes in Markdown

_BOX = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+\[( |x|X)\][ \t]+(\S.*)$", re.M)
_DUE = re.compile(r"(?:📅|🗓️?|due:?)\s*(\d{4}-\d\d-\d\d)", re.I)
_MARKS = (
    (re.compile(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]"), r"\1"),  # [[note|shown]]
    (re.compile(r"\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"(?:📅|🗓️?|⏳|🛫|➕|✅)\s*\d{4}-\d\d-\d\d|[⏫🔼🔽🔺]|(?<!\S)#[\w/-]+|<[^>]*>|\*\*|__|`|~~"), ""),
)


def checklist(
    markdown: str, where: str, url: str | None, project: str | None = None
) -> tuple[list[Found], frozenset[str]]:
    """What isn't checked off yet, and the ids of what is."""
    open_, finished = [], set()
    for mark, said in _BOX.findall(markdown):
        due = _DUE.search(said)
        title = said
        for pattern, kept in _MARKS:
            title = pattern.sub(kept, title)
        title = " ".join(title.split())
        if not title:
            continue
        source_id = f"{where}:{_digest(title)}"
        if mark == " ":
            open_.append(Found(source_id, title, url, day_of(due.group(1)) if due else None, project))
        else:
            finished.add(source_id)
    return open_, frozenset(finished)


# --- Notion


class NotionPages(Protocol):
    @property
    def configured(self) -> bool: ...
    async def task_lists(self) -> list[dict[str, Any]]: ...
    async def rows(self, list_id: str) -> list[dict[str, Any]]: ...
    async def recent(self) -> list[dict[str, Any]]: ...
    async def read(self, page_id: str) -> tuple[str, bool]: ...


_DONE = re.compile(r"^(?:done|completed?|finished|checked|erledigt)\b", re.I)
_TASKS = re.compile(r"\b(?:tasks?|to-?dos?|to do|assignments?|homework|chores?|errands?|action items?)\b", re.I)


def _done_when(properties: dict[str, Any]) -> Callable[[dict[str, Any]], bool] | None:
    """How this list says a row is finished. None: it doesn't, so it isn't a list of things to do."""
    for name, prop in properties.items():
        if prop.get("type") == "status":
            groups = (prop.get("status") or {}).get("groups") or []
            over = {i for g in groups if str(g.get("name", "")).casefold() == "complete" for i in g["option_ids"]}
            return lambda row, name=name, over=over: (  # type: ignore[misc]
                ((row.get(name) or {}).get("status") or {}).get("id") in over
            )
    for name, prop in properties.items():
        if prop.get("type") == "checkbox" and _DONE.match(name):
            return lambda row, name=name: bool((row.get(name) or {}).get("checkbox"))  # type: ignore[misc]
    return None


def _due(properties: dict[str, Any]) -> date | None:
    dates = [(n, p["date"]) for n, p in properties.items() if p.get("type") == "date" and p.get("date")]
    dates.sort(key=lambda d: not re.search(r"due|deadline|by\b", d[0], re.I))
    return day_of(str(dates[0][1].get("start") or "")) if dates else None


class NotionTasks:
    """Lists with a status or a "done" box, and unchecked boxes on pages of the last month."""

    name = "Notion"
    every = QUARTER

    def __init__(self, notion: NotionPages, *, allowed: Allowed) -> None:
        self._notion = notion
        self._allowed = allowed
        self._pages: dict[str, str] = {}  # when each was changed when it was read last

    async def look(self, now: datetime) -> Haul | None:
        if not self._notion.configured or not await self._allowed():
            return None
        open_, finished = [], set()
        for found in await self._notion.task_lists():
            properties = found.get("properties") or {}
            is_over = _done_when(properties)
            named = "".join(str(t.get("plain_text", "")) for t in found.get("title") or [])
            dated = any(p.get("type") == "date" for p in properties.values())
            if is_over is None or not (dated or _TASKS.search(named)):
                continue
            for row in await self._notion.rows(str(found["id"])):
                own = row.get("properties") or {}
                if is_over(own):
                    finished.add(str(row["id"]))
                elif not (row.get("in_trash") or row.get("archived")):
                    due = _due(own)
                    if _live(row, "last_edited_time", now) or (due is not None and due >= (now - LIVE).date()):
                        open_.append(Found(str(row["id"]), title_of(row), row.get("url"), due))
        for page in await self._notion.recent():
            changed, page_id = str(page.get("last_edited_time")), str(page["id"])
            if self._pages.get(page_id) == changed or not _live(page, "last_edited_time", now):
                continue
            text, _ = await self._notion.read(page_id)
            boxes, checked = checklist(text, page_id, page.get("url"))
            open_ += boxes
            finished |= checked
            self._pages[page_id] = changed
        return Haul(open_, frozenset(finished))


# --- GitHub


class GitHubWork(Protocol):
    @property
    def configured(self) -> bool: ...
    async def work(self) -> dict[str, list[dict[str, Any]]]: ...


class GitHubTasks:
    """Issues that are his, and pull requests waiting for his review."""

    name = "GitHub"
    every = QUARTER

    def __init__(self, github: GitHubWork, *, allowed: Allowed) -> None:
        self._github = github
        self._allowed = allowed

    async def look(self, now: datetime) -> Haul | None:
        if not self._github.configured or not await self._allowed():
            return None
        work = await self._github.work()

        def found(node: dict[str, Any], title: str) -> Found:
            project = str((node.get("repository") or {}).get("name") or "") or None
            return Found(str(node["id"]), title, node.get("url"), project=project)

        issues = [found(n, str(n["title"])) for n in work["issues"] if _live(n, "updatedAt", now)]
        reviews = [found(n, f"Review: {n['title']}") for n in work["reviews"] if _live(n, "updatedAt", now)]
        return Haul(issues + reviews, frozenset(str(n["id"]) for n in work["over"]))


# --- mail

MAIL = "in:inbox newer_than:2d -from:me -category:promotions -category:social"
MAIL_SEEN_S = 4 * 24 * 3600


class Mailbox(Protocol):
    async def search(self, query: str, *, full: bool = False) -> list[dict[str, Any]]: ...


class MailTasks:
    name = "Gmail"
    every = QUARTER

    def __init__(self, mailbox: Mailbox, reader: Reader, *, allowed: Allowed) -> None:
        self._mailbox = mailbox
        self._reader = reader
        self._allowed = allowed

    async def look(self, now: datetime) -> Haul | None:
        if not await self._allowed():
            return None
        mails = await self._mailbox.search(MAIL, full=True)
        new = [m for m in mails if await self._reader.fresh(f"mail:{m['id']}")]
        spotted = await self._reader.spot([gist(m) for m in new], [], now) if new else []
        if spotted is None:
            return None
        for mail in new:
            await self._reader.was_read(f"mail:{mail['id']}", for_s=MAIL_SEEN_S)
        found, nth = [], dict.fromkeys(range(1, len(new) + 1), 0)
        for task in spotted:
            mail_id = str(new[task.of - 1]["id"])
            url = f"https://mail.google.com/mail/u/0/#all/{mail_id}"
            found.append(Found(f"{mail_id}:{nth[task.of]}", task.title, url, day_of(task.due)))
            nth[task.of] += 1
        return Haul(found)


# --- the page he has open

_LISTY = re.compile(
    r"\b(?:assignments?|homework|coursework|to-?dos?|to do|tasks?|checklists?|my work|my issues|assigned|deadlines?"
    r"|due|planner|syllabus|classwork)\b",
    re.I,
)
STAYED = timedelta(seconds=30)
PAGE_AGAIN_S = 12 * 3600


class Pages(Protocol):
    async def read(self) -> BrowserText | None: ...


class PageTasks:
    """Only a page whose title says it's a list of things to do, once he has been on it for a moment."""

    name = "a page"
    every = timedelta(0)

    def __init__(self, pages: Pages, reader: Reader, book: TaskBook, *, seen: Callable[[], Seen | None]) -> None:
        self._pages = pages
        self._reader = reader
        self._book = book
        self._seen = seen

    async def look(self, now: datetime) -> Haul | None:
        seen = self._seen()
        if seen is None or program_of(seen.app) not in BROWSERS or not _LISTY.search(seen.title):
            return None
        key = f"page:{_digest(seen.title)}"
        if now - seen.since < STAYED or not await self._reader.fresh(key):
            return None
        page = await self._pages.read()
        if page is None:
            return None
        site = site_of(page.url)
        spotted = await self._reader.spot([f"{page.title}\n\n{page.text}"], await self._book.titles(site), now)
        if spotted is None:
            return None
        await self._reader.was_read(key, for_s=PAGE_AGAIN_S)
        return Haul([Found(_digest(t.title), t.title, page.url, day_of(t.due)) for t in spotted], name=site)


# --- Obsidian

NOTES_EVERY = timedelta(hours=1)
VAULT_AGAIN = timedelta(days=1)
ASK_S = 15.0
READ_TOGETHER = 5


class ObsidianTasks:
    """Checkboxes in the notes of whatever vaults are on his PC. A vault is a folder with .obsidian in it."""

    name = "Obsidian"
    every = QUARTER

    def __init__(self, link: Link, *, places: Callable[[], Sequence[str]]) -> None:
        self._link = link
        self._places = places
        self._vaults: list[str] = []
        self._searched: datetime | None = None
        self._read: datetime | None = None

    async def look(self, now: datetime) -> Haul | None:
        if not self._link.allows(DesktopAction.FILES) or (self._read and now - self._read < NOTES_EVERY):
            return None
        if self._searched is None or now - self._searched >= VAULT_AGAIN:
            places = await asyncio.to_thread(self._places)
            hits = [p for place in places for p in await self._search(place, ".obsidian", now)]
            self._vaults = [str(p.parent) for h in hits if (p := PureWindowsPath(h)).name == ".obsidian"]
            self._searched = now
        if not self._vaults:
            return None
        self._read = now
        notes = [n for v in self._vaults for n in await self._search(v, ".md", now) if n.lower().endswith(".md")]
        open_, finished = list[Found](), frozenset[str]()
        for i in range(0, len(notes), READ_TOGETHER):
            some = notes[i : i + READ_TOGETHER]
            texts = await asyncio.gather(*(self._ask({"do": "read", "path": n}, now) for n in some))
            for note, text in zip(some, texts, strict=True):
                boxes, checked = checklist(text, _digest(note), None, PureWindowsPath(note).stem)
                open_ += boxes
                finished |= checked
        return Haul(open_, finished)

    async def _search(self, folder: str, name: str, now: datetime) -> list[str]:
        out = await self._ask({"do": "search", "path": folder, "name": name}, now)
        return [line.strip() for line in out.splitlines() if re.match(r"^[A-Za-z]:\\", line.strip())]

    async def _ask(self, arguments: dict[str, object], now: datetime) -> str:
        try:
            result = await self._link.ask(
                DesktopAction.FILES, arguments, since=now, limit_s=ASK_S, caution=Caution.NONE
            )
        except ToolFailure:
            return ""
        return "" if isinstance(result, str) or result.status != "done" else result.output
