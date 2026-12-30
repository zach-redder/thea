"""Focus sessions: starting, what's kept out, what Zach allows, and what's remembered. Synthetic data."""

import asyncio
from collections.abc import AsyncIterator, Iterator, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from connector_fakes import CTX, by_name
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.browser import BrowserLink
from thea_agent.channels.live import LiveFeed
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.focus.session import JUDGED_A_DAY, LONGEST, Focus, Verdict, focus_tools
from thea_agent.focus.tasks import Task, TaskBook, TaskError
from thea_agent.focus.workspace import Opened
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.main import create_app
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.runtime.protocols import Protocol, Protocols, Step
from thea_agent.tools.registry import ToolContext, ToolFailure
from thea_contracts import BrowserCover, BrowserFocus, BrowserPage, ToBrowser
from thea_db.models.thea import Config, FocusRulings, FocusSessions, FocusUses

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)
WIKI = ("https://en.wikipedia.org/wiki/Kite", "Kite - Wikipedia")
VIDEO = ("https://www.youtube.com/watch?v=cats", "Funny cats - YouTube")
FEED = ("https://www.youtube.com/", "YouTube")


class Desk:
    def __init__(self) -> None:
        self.now = NOW
        self.minimized: list[str] = []
        self.notes: list[str] = []
        self.sent: list[ToBrowser] = []
        self.asked: list[str] = []
        self.verdict: Verdict | None = Verdict(verdict="fits", why="")
        self.ran: list[str] = []

    async def minimize(self, title: str) -> bool:
        self.minimized.append(title)
        return True

    async def note(self, title: str, body: str, tag: str = "") -> bool:
        self.notes.append(body)
        return True

    async def send(self, message: ToBrowser) -> None:  # as the browser
        self.sent.append(message)

    async def structured(self, request: ClaudeRequest, **kwargs: Any) -> Any:  # as the model
        self.asked.append(str(request.messages[0]["content"]))
        if self.verdict is None:
            raise LLMUnavailable("down")
        return self.verdict

    async def lights(self) -> list[str]:
        return []

    @property
    def covered(self) -> list[BrowserCover]:
        return [m for m in self.sent if isinstance(m, BrowserCover)]


Set = tuple[Focus, Desk, TaskBook, BrowserLink]


@pytest.fixture
async def desk(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any
) -> AsyncIterator[Set]:
    db_session.execute(insert(Config).values(name="T", timezone="America/New_York", default_model="b", fast_model="s"))
    db_session.commit()
    redis, around = AsyncRedis.from_url(redis_url, decode_responses=True), Desk()
    protocols = Protocols(db_session_factory, redis, lights=around.lights)

    async def run(steps: list[Step], protocol: Protocol, ctx: ToolContext) -> list[str]:
        around.ran += [s.tool for s in steps]
        return []

    protocols._run = run  # type: ignore[method-assign]
    book, link = TaskBook(db_session_factory), BrowserLink()
    focus = Focus(
        db_session_factory,
        redis,
        around,
        book,
        link,
        protocols,
        LiveFeed(),
        minimize=around.minimize,
        note=around.note,
        clock=lambda: around.now,
    )
    focus.settle_s = 0
    link.attach(around)
    yield focus, around, book, link
    await focus.close()
    await redis.aclose()


async def go(focus: Focus, where: tuple[str, str], tab: int = 1) -> None:
    focus.page_in_front(BrowserPage(tab=tab, url=where[0], title=where[1]))
    await focus.settled()


async def started(desk: Set, *titles: str) -> list[int]:
    focus, _, book, _ = desk
    ids = [(await book.add(t, NOW)).id for t in titles or ("Write about kites",)]
    await focus.start(ids, NOW)
    return ids


async def test_nothing_is_watched_without_a_session(desk: Set, db_session: Session) -> None:
    focus, around, *_ = desk
    await go(focus, FEED)
    focus.app_in_front("hades2.exe", "Hades II", True)
    await focus.settled()
    assert around.sent == [] and around.minimized == [] and around.asked == []
    assert db_session.execute(select(FocusUses)).first() is None


async def test_a_session_has_its_tasks_and_starts_the_room_with_it(desk: Set) -> None:
    focus, around, *_ = desk
    ids = await started(desk, "Write about kites", "Draw a kite")
    state = await focus.state()
    assert state is not None and [t.id for t in state.tasks] == ids
    assert "desktop_windows" in around.ran
    told = [m for m in around.sent if isinstance(m, BrowserFocus)][-1]
    assert told.on and [t.title for t in told.tasks] == ["Write about kites", "Draw a kite"]
    await focus.end()
    last = around.sent[-1]
    assert await focus.state() is None and isinstance(last, BrowserFocus) and not last.on


async def test_a_feed_turns_into_the_task_list_at_once(desk: Set) -> None:
    focus, around, *_ = desk
    await started(desk)
    await go(focus, FEED, tab=7)
    [cover] = around.covered
    assert (cover.tab, cover.url) == (7, FEED[0]) and around.asked == []


async def test_a_page_is_judged_by_what_it_is_for(desk: Set) -> None:
    focus, around, *_ = desk
    await started(desk)
    await go(focus, WIKI)
    assert around.covered == [] and "Write about kites" in around.asked[0] and "Kite - Wikipedia" in around.asked[0]
    around.verdict = Verdict(verdict="off", why="Cat videos")
    await go(focus, VIDEO)
    assert [c.why for c in around.covered] == ["Cat videos"]
    asked = len(around.asked)
    await go(focus, VIDEO)  # known by now
    assert len(around.asked) == asked and len(around.covered) == 2


async def test_doubt_and_no_answer_leave_it_open(desk: Set) -> None:
    focus, around, *_ = desk
    await started(desk)
    around.verdict = Verdict(verdict="unsure", why="")
    await go(focus, VIDEO)
    around.verdict = None
    await go(focus, WIKI)
    assert around.covered == []


async def test_saying_its_fine_brings_it_back_and_is_remembered(desk: Set, db_session: Session) -> None:
    focus, around, *_ = desk
    await started(desk)
    around.verdict = Verdict(verdict="off", why="Cat videos")
    await go(focus, VIDEO)
    await focus.fine(VIDEO[0], VIDEO[1])
    await go(focus, VIDEO)
    assert len(around.covered) == 1
    ruling = db_session.execute(select(FocusRulings.kind, FocusRulings.target, FocusRulings.fits)).one()
    assert tuple(ruling) == ("page", "youtube.com/watch?v=cats", True)
    around.verdict = Verdict(verdict="fits", why="")
    await go(focus, ("https://www.youtube.com/watch?v=dogs", "Dogs - YouTube"))
    assert "Funny cats" in around.asked[-1]  # she learns from it


async def test_a_feed_brought_back_is_fine_for_this_session_only(desk: Set) -> None:
    focus, around, book, _ = desk
    ids = await started(desk)
    await focus.fine(FEED[0], FEED[1])
    await go(focus, FEED)
    assert around.covered == []
    await focus.end()
    await focus.start(ids, NOW)
    await focus.settled()
    await go(focus, FEED)
    assert around.covered != []


async def test_a_whole_site_can_be_fine_for_good(desk: Set) -> None:
    focus, around, *_ = desk
    await started(desk)
    await focus.fine(FEED[0], FEED[1], whole_site=True)
    await go(focus, FEED)
    await focus.end()
    await focus.start([(await desk[2].add("Another", NOW)).id], NOW)
    await go(focus, FEED)
    assert around.covered == [] and around.asked == []


async def test_he_can_say_something_is_off(desk: Set) -> None:
    focus, around, *_ = desk
    await started(desk)
    await go(focus, WIKI)
    assert await focus.off_now()
    assert [c.url for c in around.covered] == [WIKI[0]]
    await go(focus, WIKI)
    assert len(around.covered) == 2 and len(around.asked) == 1


async def test_a_game_is_put_away_not_closed(desk: Set) -> None:
    focus, around, *_ = desk
    await started(desk)
    focus.app_in_front("hades2.exe", "Hades II", True)
    await focus.settled()
    assert around.minimized == ["Hades II"] and "Hades II" in around.notes[-1]
    await focus.fine_last()
    focus.app_in_front("hades2.exe", "Hades II", True)
    await focus.settled()
    assert len(around.minimized) == 1


async def test_a_browser_without_the_extension_is_only_told(desk: Set) -> None:
    focus, around, _, link = desk
    await started(desk)
    focus.app_in_front("comet.exe", "Funny cats - YouTube - Comet", False)
    await focus.settled()
    assert around.asked == [] and around.minimized == []  # the extension says what page it is
    link.detach(around)
    around.verdict = Verdict(verdict="off", why="Cat videos")
    focus.app_in_front("comet.exe", "Funny cats - YouTube - Comet", False)
    await focus.settled()
    assert around.minimized == [] and "Cat videos" in around.notes[-1]


async def test_what_was_used_is_added_up(desk: Set, db_session: Session) -> None:
    focus, around, *_ = desk
    await started(desk)
    for seconds, where in ((60, WIKI), (0, ("https://a.com/x", "A")), (30, WIKI)):
        await go(focus, where)
        around.now += timedelta(seconds=seconds)
    focus.app_in_front("Code.exe", "notes.md - Code", False)
    await focus.settled()
    around.now += timedelta(seconds=20)
    await focus.end()
    rows = db_session.execute(select(FocusUses.kind, FocusUses.target, FocusUses.seconds)).all()
    assert sorted(tuple(r) for r in rows) == [("app", "code.exe", 20), ("page", WIKI[0], 90)]


async def test_private_mode_keeps_nothing(desk: Set, db_session: Session) -> None:
    focus, around, *_ = desk
    await started(desk)
    db_session.execute(update(Config).values(privacy_mode=True))
    db_session.commit()
    await go(focus, WIKI)
    around.now += timedelta(seconds=60)
    await focus.end()
    assert db_session.execute(select(FocusUses)).first() is None


async def test_it_ends_by_the_clock_when_its_tasks_are_done_or_forgotten(desk: Set) -> None:
    focus, around, book, _ = desk
    [one] = await started(desk)
    await focus.end()
    await focus.start([one], NOW, minutes=25)
    await focus.fire(NOW + timedelta(minutes=24))
    assert await focus.state() is not None
    await focus.fire(NOW + timedelta(minutes=25))
    assert await focus.state() is None and "25 minutes" in around.notes[-1]
    await focus.start([one], NOW)
    await book.settle(one, "done", NOW)
    await focus.fire(NOW + timedelta(minutes=5))
    assert await focus.state() is None
    two = (await book.add("Another", NOW)).id
    await focus.start([two], NOW)
    await focus.fire(NOW + LONGEST)
    assert await focus.state() is None


async def test_it_survives_a_restart(desk: Set, db_session_factory: sessionmaker[Session], redis_url: str) -> None:
    focus, around, book, link = desk
    ids = await started(desk)
    again = Focus(
        db_session_factory,
        focus._redis,
        around,
        book,
        link,
        focus._protocols,
        LiveFeed(),
        minimize=around.minimize,
        note=around.note,
        clock=lambda: around.now,
    )
    await again.fire(NOW + timedelta(minutes=1))
    state = await again.state()
    assert state is not None and [t.id for t in state.tasks] == ids
    await again.close()


async def test_there_is_a_limit_on_asking(desk: Set, monkeypatch: pytest.MonkeyPatch) -> None:
    focus, around, *_ = desk
    assert JUDGED_A_DAY <= 500
    monkeypatch.setattr("thea_agent.focus.session.JUDGED_A_DAY", 1)
    await started(desk)
    await go(focus, WIKI)
    await go(focus, VIDEO)
    assert len(around.asked) == 1 and around.covered == []


async def test_the_focus_protocol_and_a_session_are_one_thing(desk: Set, db_session: Session) -> None:
    focus, around, book, _ = desk
    ctx = replace(CTX, now=NOW)
    said = await focus._protocols.begin("focus", ctx)
    assert await focus.state() is None and "task" in said.lower()  # nothing to work on yet
    await book.add("Write about kites", NOW)
    await focus._protocols.end(ctx)
    said = await focus._protocols.begin("focus", ctx)
    assert "Write about kites" in said and await focus.state() is not None
    await focus._protocols.begin("movie night", ctx)
    assert await focus.state() is None
    assert db_session.execute(select(FocusSessions.ended_at)).scalar_one() is not None


async def test_other_peoples_titles_are_marked(desk: Set) -> None:
    focus, _, book, _ = desk
    tools, ctx = by_name(focus_tools(focus, book)), replace(CTX, now=NOW, read_outside=set())
    for n in (1, 2):
        await book.bring_in(f"Report {n}", NOW, source="Gmail", source_id=str(n))
    with pytest.raises(TaskError):  # which one: both titles are in the question
        await tools["focus_start"].handler({"tasks": ["report"]}, ctx)
    assert ctx.read_outside == {"focus_start"}
    # A protocol can't mark anything, so it doesn't say the title.
    said = await focus._protocols.begin("focus", replace(CTX, now=NOW))
    assert "Report" not in said and await focus.state() is not None


async def test_her_tools(desk: Set) -> None:
    focus, around, book, _ = desk
    tools, ctx = by_name(focus_tools(focus, book)), replace(CTX, now=NOW)
    with pytest.raises(ToolFailure):
        await tools["focus_change"].handler({"do": "end"}, ctx)
    await book.add("Write about kites", NOW)
    said = await tools["focus_start"].handler({"tasks": ["kites", "Buy string"], "minutes": 50}, ctx)
    assert "Write about kites" in said and "Buy string" in said  # one that isn't on the list is put there
    state = await focus.state()
    assert state is not None and state.until == NOW + timedelta(minutes=50)
    await go(focus, FEED)
    await tools["focus_change"].handler({"do": "allow"}, ctx)
    await go(focus, FEED)
    assert len(around.covered) == 1
    assert "Write about kites" in await tools["focus_change"].handler({"do": "status"}, ctx)
    await tools["focus_change"].handler({"do": "end"}, ctx)
    assert await focus.state() is None


@pytest.fixture
def client(
    db_session: Session, db_session_factory: sessionmaker[Session], db_engine: Engine, redis_url: str, redis_client: Any
) -> Iterator[TestClient]:
    db_session.execute(insert(Config).values(timezone="America/New_York"))
    services = assemble_services(
        engine=db_engine,
        session_factory=db_session_factory,
        redis=AsyncRedis.from_url(redis_url, decode_responses=True),
        llm=_NoKeyLLM(),
        extraction_llm=_NoKeyLLM(),
        embedder=None,
    )
    settings = Settings(thea_api_token=SecretStr("test-token"), environment="test")
    app = create_app(settings, services=services)
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as c:
        yield c


def test_the_browser_over_its_socket(client: TestClient) -> None:
    task = client.post("/api/v1/tasks/create", json={"title": "Write about kites"}).json()
    assert client.get("/api/v1/focus").json()["session"] is None
    with client.websocket_connect("/api/v1/browser") as ws:
        ws.send_json({"type": "auth", "token": "test-token"})
        assert ws.receive_json() == {"type": "ready"}
        assert ws.receive_json()["on"] is False
        started = client.post("/api/v1/focus/start", json={"task_ids": [task["id"]], "minutes": 25})
        assert started.status_code == 200, started.text
        assert started.json()["browser"] is True and started.json()["session"]["tasks"][0]["id"] == task["id"]
        assert ws.receive_json()["tasks"][0]["title"] == "Write about kites"
        ws.send_text("nonsense")
        ws.send_json({"kind": "browser_page", "tab": 3, "url": FEED[0], "title": FEED[1]})
        cover = ws.receive_json()
        assert (cover["kind"], cover["tab"]) == ("browser_cover", 3)
        kept_out = client.get("/api/v1/focus").json()["session"]["kept_out"]
        assert [k["title"] for k in kept_out] == ["YouTube"]
        ws.send_json({"kind": "browser_done", "task_id": task["id"]})
        for _ in range(3):
            if (told := ws.receive_json())["kind"] == "browser_focus" and not told["tasks"]:
                break
        else:
            raise AssertionError("it never heard the task was done")
        client.post("/api/v1/focus/end")
    assert client.get("/api/v1/focus").json() == {"session": None, "browser": False}
    assert client.post("/api/v1/focus/start", json={"task_ids": [9999]}).status_code == 404


def test_the_browser_needs_the_token(client: TestClient) -> None:
    with client.websocket_connect("/api/v1/browser") as ws:
        ws.send_json({"type": "auth", "token": "wrong"})
        assert ws.receive()["type"] == "websocket.close"


async def test_a_new_page_drops_the_one_being_thought_about(desk: Set) -> None:
    focus, around, *_ = desk
    await started(desk)
    focus.settle_s = 0.05
    focus.page_in_front(BrowserPage(tab=1, url=VIDEO[0], title=VIDEO[1]))
    await asyncio.sleep(0.01)
    await go(focus, WIKI)
    assert len(around.asked) == 1 and "Wikipedia" in around.asked[0]


async def test_starting_opens_the_workspace_once_and_lets_it_stay(desk: Set) -> None:
    focus, around, book, _ = desk
    opened_for: list[list[str]] = []

    async def open_for(tasks: Sequence[Task], now: datetime) -> Opened:
        opened_for.append([t.title for t in tasks])
        return Opened(["Kites"], [FEED[0]])

    focus.opens = open_for
    ids = await started(desk)
    await focus.opened()
    assert opened_for == [["Write about kites"]] and "Kites" in around.notes[-1]
    await go(focus, FEED)
    assert around.covered == []  # what she opened herself is fine
    two = (await book.add("Draw a kite", NOW)).id
    await focus.start([*ids, two], NOW)
    await focus.opened()
    assert opened_for[1:] == [["Draw a kite"]]  # only what the new one needs
