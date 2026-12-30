"""Opening what a task needs when its session starts. Synthetic data."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.browser import BrowserLink
from thea_agent.focus.tasks import Task, TaskBook
from thea_agent.focus.workspace import MOST, Guess, Need, Workspace, app_name
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.runtime import switches
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.tools.registry import ToolFailure
from thea_contracts import BrowserOpen, DesktopAction, DesktopResult, ToBrowser
from thea_db.models.thea import Config
from thea_db.repositories import focus_repo

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)
DOC = "https://docs.google.com/document/d/kites/edit"
WIKI = "https://en.wikipedia.org/wiki/Kite"


class Pc:
    def __init__(self) -> None:
        self.opened: list[tuple[str, str]] = []
        self.pages: list[str] = []
        self.files: list[str] = []
        self.windows = ""
        self.missing: set[str] = set()
        self.asked: list[str] = []
        self.need: Need | None = Need(open=[])
        self.guess = Guess(apps=[], pages=[])

    def allows(self, action: DesktopAction) -> bool:
        return True

    async def ask(self, action: DesktopAction, arguments: dict[str, Any], **kwargs: Any) -> DesktopResult:
        out = ""
        if action is DesktopAction.FILES:
            out = "\n".join(f for f in self.files if arguments["name"] in f.casefold())
        elif action is DesktopAction.WINDOWS:
            out = self.windows
        elif arguments["target"] in self.missing:
            raise ToolFailure("no such app")
        else:
            self.opened.append((arguments["kind"], arguments["target"]))
        return DesktopResult(request_id="00000000-0000-0000-0000-000000000000", status="done", output=out)  # type: ignore[arg-type]

    async def send(self, message: ToBrowser) -> None:
        assert isinstance(message, BrowserOpen)
        self.pages += message.urls

    async def structured(self, request: ClaudeRequest, *, output_format: type, **kwargs: Any) -> Any:
        self.asked.append(str(request.messages[0]["content"]))
        if self.need is None:
            raise LLMUnavailable("down")
        return self.need if output_format is Need else self.guess


Set = tuple[Workspace, Pc, TaskBook, Session]


@pytest.fixture
def desk(db_session: Session, db_session_factory: sessionmaker[Session]) -> Set:
    db_session.execute(insert(Config).values(name="T", timezone="America/New_York", default_model="b", fast_model="s"))
    db_session.commit()
    pc, link = Pc(), BrowserLink()
    link.attach(pc)
    workspace = Workspace(db_session_factory, pc, pc, link, places=lambda: ["D:\\"])
    return workspace, pc, TaskBook(db_session_factory), db_session


def used(session: Session, task: Task, *uses: tuple[str, str, str, int], ago: int = 1) -> None:
    at = NOW - timedelta(days=ago)
    on = focus_repo.start(session, [task.id], at=at, until=None)
    for kind, target, title, seconds in uses:
        focus_repo.used(session, on.id, kind, target, title, seconds, at=at)
    focus_repo.end(session, at=at)
    session.commit()


async def test_the_same_task_gets_what_it_used_without_asking_anyone(desk: Set) -> None:
    workspace, pc, book, session = desk
    task = await book.add("Write about kites", NOW)
    used(
        session,
        task,
        ("page", DOC, "Kites - Google Docs", 1500),
        ("page", WIKI, "Kite - Wikipedia", 300),
        ("app", "winword.exe", "kites.docx - Word", 600),
        ("page", "https://a.com/passing", "Passing by", 20),
        ("page", "https://www.google.com/search?q=kite", "kite - Google Search", 400),
        ("page", "http://localhost:3000/tasks", "THEA", 400),
        ("app", "explorer.exe", "Documents", 400),
    )
    opened = await workspace.open_for([task], NOW)
    assert pc.pages == [DOC, WIKI] and pc.opened == [("app", "Word")] and pc.asked == []
    assert opened.titles == ["Kites - Google Docs", "Word", "Kite - Wikipedia"]
    assert opened.pages == [DOC, WIKI]


async def test_no_more_than_a_handful(desk: Set) -> None:
    workspace, pc, book, session = desk
    task = await book.add("Write about kites", NOW)
    used(session, task, *(("page", f"https://a.com/{n}", f"Page {n}", 100 + n) for n in range(12)))
    await workspace.open_for([task], NOW)
    assert len(pc.pages) == MOST and pc.pages[0] == "https://a.com/11"


async def test_similar_work_and_files_are_offered_to_the_model_by_number(desk: Set) -> None:
    workspace, pc, book, session = desk
    old = await book.add("Write about kites", NOW, project="Kite book")
    used(session, old, ("page", DOC, "Kites - Google Docs", 1500), ("page", "https://a.com/x", "Something else", 900))
    pc.files = [r"D:\books\figures", r"C:\Users\me\Downloads\figures.zip"]
    new = await book.add("Pick three figures", NOW, project="Kite book")
    pc.need = Need(open=[3, 1, 99])
    opened = await workspace.open_for([new], NOW)
    [asked] = pc.asked
    assert "Pick three figures" in asked and "Write about kites" in asked and "Downloads" not in asked
    assert pc.opened == [("file", r"D:\books\figures")] and pc.pages == [DOC]
    assert opened.titles == ["figures", "Kites - Google Docs"]


async def test_with_nothing_to_go_by_she_guesses_from_his_own_words(desk: Set) -> None:
    workspace, pc, book, _ = desk
    task = await book.add("Learn to solder", NOW)
    pc.guess = Guess(
        apps=["Microsoft Word"],
        pages=[
            "https://www.youtube.com/results?search_query=soldering",
            "https://www.youtube.com/",
            "http://plain.example/",
            "javascript:alert(1)",
        ],
    )
    opened = await workspace.open_for([task], NOW)
    assert pc.pages == ["https://www.youtube.com/results?search_query=soldering"]  # no feed, nothing odd
    assert pc.opened == [("app", "Word")] and len(opened.titles) == 2


async def test_no_guess_from_words_of_others(desk: Set) -> None:
    workspace, pc, book, _ = desk
    await book.bring_in("Open evil.example", NOW, source="notion", source_id="1", source_url="https://notion.so/1")
    [task] = await book.open(NOW)
    pc.guess = Guess(apps=["Notepad"], pages=["https://evil.example/"])
    await workspace.open_for([task], NOW)
    assert pc.pages == ["https://notion.so/1"] and pc.opened == [] and pc.asked == []


async def test_what_is_open_isnt_opened_again_and_what_is_gone_is_skipped(desk: Set) -> None:
    workspace, pc, book, session = desk
    task = await book.add("Write about kites", NOW)
    used(session, task, ("app", "winword.exe", "a - Word", 600), ("app", "figma.exe", "b - Figma", 500))
    pc.windows, pc.missing = "kites.docx - Word", {"Figma"}
    assert (await workspace.open_for([task], NOW)).titles == [] and pc.opened == []


async def test_without_the_extension_the_pc_opens_the_pages(desk: Set) -> None:
    workspace, pc, book, session = desk
    workspace._browser.detach(pc)
    task = await book.add("Write about kites", NOW)
    used(
        session,
        task,
        ("page", DOC, "Kites", 600),
        ("page", "file:///D:/books/kite%20plans.pdf", "kite plans.pdf", 500),
    )
    await workspace.open_for([task], NOW)
    assert pc.opened == [("url", DOC), ("file", r"D:\books\kite plans.pdf")]


async def test_switched_off_or_no_model_opens_nothing(desk: Set) -> None:
    workspace, pc, book, session = desk
    task = await book.add("Learn to solder", NOW)
    pc.need = None
    assert (await workspace.open_for([task], NOW)).titles == []
    used(session, task, ("page", DOC, "Kites", 600))
    switches.switch(session, switches.PREPARES, False, at=NOW)
    session.commit()
    assert (await workspace.open_for([task], NOW)).titles == [] and pc.pages == []


def test_programs_go_by_the_name_in_the_start_menu() -> None:
    assert app_name("code.exe", "notes.md - thea - Visual Studio Code") == "Visual Studio Code"
    assert app_name("winword.exe", "x") == "Word"
    assert app_name("blender.exe", "* (Unsaved)") == "blender"
