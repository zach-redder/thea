"""Opens what a task needs when its session starts (docs/focus.md).

What the same task used before, without asking anyone. Otherwise the fast model picks from what earlier sessions used
and from files with the task's words in their name, by number, so it can't open anything else. With nothing to go by it
guesses, and then it sees only Zach's own words: no page's title can talk it into an address.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path, PureWindowsPath
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.browser import BrowserLink
from thea_agent.focus.relevance import page_at_once, page_key, program_of, worth_opening
from thea_agent.focus.tasks import Task
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime import switches
from thea_agent.runtime.context_builder import ClaudeRequest, clean_awareness_text
from thea_agent.runtime.preparing import Link, find_files, open_on_pc, rank, words_of
from thea_agent.tools.registry import ToolFailure
from thea_contracts import BrowserOpen, Caution, DesktopAction
from thea_db.db import transaction
from thea_db.repositories import config_repo, focus_repo
from thea_db.repositories.focus_repo import Earlier

logger = logging.getLogger(__name__)

MOST = 5
MOST_GUESSED = 3
WORTH_S = 60  # less than a minute in it wasn't work
BACK = timedelta(days=120)
MAX_OFFERED, MAX_FILES = 30, 12
MAX_TOKENS = 200
LOOK_S = 10.0
HIS_WORDS = frozenset({"zach", "thea"})  # where a task's title can come from without being someone else's

# Programs whose file isn't called what the Start menu calls them.
_NAMES = {
    "winword": "Word",
    "excel": "Excel",
    "powerpnt": "PowerPoint",
    "onenote": "OneNote",
    "code": "Visual Studio Code",
    "idea64": "IntelliJ IDEA",
    "pycharm64": "PyCharm",
    "webstorm64": "WebStorm",
    "sublime_text": "Sublime Text",
    "acrobat": "Adobe Acrobat",
}

Kind = Literal["page", "app", "file"]


class Need(BaseModel):
    open: list[int] = Field(description="Numbers from the list, best first. Empty if nothing clearly belongs")


class Guess(BaseModel):
    apps: list[str] = Field(description="Names of programs")
    pages: list[str] = Field(description="https addresses")


@dataclass(frozen=True)
class Opened:
    titles: list[str]
    pages: list[str]


@dataclass(frozen=True)
class _Thing:
    kind: Kind
    target: str
    title: str
    about: str = ""  # for the model


@cache
def _instructions(name: str) -> str:
    return (Path(__file__).parent / name).read_text(encoding="utf-8").strip()


def app_name(app: str, title: str) -> str:
    """What the Start menu calls it, as well as can be told."""
    program = program_of(app)
    last = title.rsplit(" - ", 1)[-1].strip()
    if program in _NAMES:
        return _NAMES[program]
    return last if " - " in title and program in last.casefold() else program


def _file_of(url: str) -> str:
    return str(PureWindowsPath(unquote(urlsplit(url).path).lstrip("/")))


def _thing(use: Earlier) -> _Thing:
    about = f"{use.seconds // 60} min, while on: {'; '.join(use.tasks)}"
    if use.kind == "app":
        name = app_name(use.target, use.title)
        return _Thing("app", name, name, about)
    if use.target.startswith("file:"):
        return _Thing("file", _file_of(use.target), use.title, about)
    return _Thing("page", use.target, use.title, about)


def _once(things: Sequence[_Thing]) -> list[_Thing]:
    found: dict[tuple[str, str], _Thing] = {}
    for thing in things:
        found.setdefault(
            (thing.kind, page_key(thing.target) if thing.kind == "page" else thing.target.casefold()), thing
        )
    return list(found.values())


class Workspace:
    def __init__(
        self,
        factory: sessionmaker[Session],
        llm: StructuredLLM,
        link: Link,
        browser: BrowserLink,
        *,
        places: Callable[[], Sequence[str]],
    ) -> None:
        self._factory = factory
        self._llm = llm
        self._link = link
        self._browser = browser
        self._places = places

    async def open_for(self, tasks: Sequence[Task], now: datetime) -> Opened:
        nothing = Opened([], [])
        if not tasks or not self._link.allows(DesktopAction.OPEN):
            return nothing

        def read() -> tuple[str | None, list[Earlier]] | None:
            with transaction(self._factory) as session:
                config = config_repo.get_config(session)
                if config is None or not switches.is_on(session, switches.PREPARES):
                    return None
                model = None if config.privacy_mode else config.fast_model or config.default_model
                return model, focus_repo.earlier(session, since=now - BACK)

        known = await asyncio.to_thread(read)
        if known is None:
            return nothing
        model, before = known
        before = [u for u in before if u.seconds >= WORTH_S and worth_opening(u.kind, u.target)]
        own = [_Thing("page", u, t.title) for t in tasks if (u := t.source_url or "").startswith("https://")]
        ids = {t.id for t in tasks}
        wanted = [_thing(u) for u in before if ids.intersection(u.task_ids)]
        if not wanted and model is not None:
            wanted = await self._pick(tasks, before, now, model)
            if not wanted and not own and all(t.source in HIS_WORDS for t in tasks):
                wanted = await self._guess(tasks, model)
        return await self._open(_once([*own, *wanted])[:MOST], now)

    async def _pick(self, tasks: Sequence[Task], before: list[Earlier], now: datetime, model: str) -> list[_Thing]:
        projects = {t.project.casefold() for t in tasks if t.project}
        words = words_of(" ".join(f"{t.title} {t.project or ''}" for t in tasks))

        def near(use: Earlier) -> tuple[int, int]:
            about = " ".join([*use.tasks, use.title]).casefold()
            return (
                2 if projects.intersection(use.projects) else 1 if any(w in about for w in words) else 0
            ), use.seconds

        offered = _once([_thing(u) for u in sorted(before, key=near, reverse=True)])[:MAX_OFFERED]
        if words and self._link.allows(DesktopAction.FILES):
            places = await asyncio.to_thread(self._places)
            found = rank(await find_files(self._link, places, words, now), words)[:MAX_FILES]
            offered += [_Thing("file", path, PureWindowsPath(path).name, "a file or folder") for path in found]
        if not offered:
            return []
        lines = [
            f"{n}. {clean_awareness_text(t.title, 150)} [{clean_awareness_text(t.target, 200)}] "
            f"({clean_awareness_text(t.about, 200)})"
            for n, t in enumerate(offered, 1)
        ]
        request = _request("workspace.md", [*_about(tasks), "<list>", *lines, "</list>"])
        try:
            need = await self._llm.structured(request, model=model, max_tokens=MAX_TOKENS, output_format=Need)
        except LLMUnavailable as err:
            logger.warning("couldn't pick what to open (%s)", type(err).__name__)
            return []
        return [offered[n - 1] for n in dict.fromkeys(need.open) if 1 <= n <= len(offered)]

    async def _guess(self, tasks: Sequence[Task], model: str) -> list[_Thing]:
        request = _request("guess.md", _about(tasks))
        try:
            guess = await self._llm.structured(request, model=model, max_tokens=MAX_TOKENS, output_format=Guess)
        except LLMUnavailable as err:
            logger.warning("couldn't guess what to open (%s)", type(err).__name__)
            return []
        words = [t.title for t in tasks]
        pages = [p for p in guess.pages if p.startswith("https://") and page_at_once(p, "", words) is not False]
        names = [a.strip().removeprefix("Microsoft ") for a in guess.apps]  # the Start menu says Word
        things = [_Thing("app", name, name) for name in names if name]
        return [*things, *(_Thing("page", p, urlsplit(p).hostname or p) for p in pages)][:MOST_GUESSED]

    async def _open(self, things: list[_Thing], now: datetime) -> Opened:
        windows = await self._windows(now) if any(t.kind == "app" for t in things) else []
        in_browser = self._browser.connected
        titles, pages = [], []
        for thing in things:
            if thing.kind == "page":
                if not in_browser and not await open_on_pc(self._link, thing.target, now):
                    continue
                pages.append(thing.target)
            elif thing.kind == "app":
                name = thing.target.casefold()
                if any(name in w.rsplit(" - ", 1)[-1].casefold() for w in windows):
                    continue  # it's open already
                if not await open_on_pc(self._link, thing.target, now, kind="app"):
                    continue
            elif not await open_on_pc(self._link, thing.target, now):
                continue
            titles.append(thing.title)
        if pages and in_browser:
            await self._browser.send_one(BrowserOpen(urls=pages))
        return Opened(titles, pages)

    async def _windows(self, now: datetime) -> list[str]:
        if not self._link.allows(DesktopAction.WINDOWS):
            return []
        try:
            result = await self._link.ask(
                DesktopAction.WINDOWS, {"do": "list"}, since=now, limit_s=LOOK_S, caution=Caution.NONE
            )
        except ToolFailure:
            return []
        return [] if isinstance(result, str) or result.status != "done" else result.output.splitlines()


def _about(tasks: Sequence[Task]) -> list[str]:
    def one(task: Task) -> str:
        more = "; ".join(m for m in (task.project, task.notes) if m)
        return clean_awareness_text(task.title + (f" ({more})" if more else ""), 400)

    return ["<tasks>", *(f"- {one(t)}" for t in tasks), "</tasks>"]


def _request(instructions: str, lines: list[str]) -> ClaudeRequest:
    return ClaudeRequest(
        system=[{"type": "text", "text": _instructions(instructions)}],
        messages=[{"role": "user", "content": "\n".join(lines)}],
    )
