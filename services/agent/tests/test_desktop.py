"""The desktop bridge, agent side: asked over the app's own socket, confirmed there, gone when it closes."""

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis import Redis as SyncRedis
from redis.asyncio import Redis
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert, select
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.desktop import DesktopLink
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.llm.claude_client import LLMUnavailable, ToolUse
from thea_agent.main import create_app
from thea_agent.tools.desktop import desktop_tools
from thea_agent.tools.executor import ToolExecutor, ToolFinished, ToolOutcome
from thea_agent.tools.registry import ToolContext, ToolDeclined, ToolFailure, ToolRegistry
from thea_contracts import DesktopAction, DesktopHello, DesktopReport, DesktopRequest, DesktopResult
from thea_db.control_store import ControlStore
from thea_db.models.thea import Config, Conversations, ToolCalls, Tools
from thea_db.repositories.tool_repo import ToolGroup
from thea_db.session_store import SessionStore

ALL = list(DesktopAction)
TOKEN = "test-token"


@pytest.fixture
def make_client(
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    db_engine: Engine,
    redis_url: str,
    redis_client: SyncRedis,
) -> Iterator[Callable[..., TestClient]]:
    db_session.execute(insert(Config).values(name="THEA", default_model="model-big", fast_model="model-small"))
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    stack = ExitStack()

    def build(llm: Any) -> TestClient:
        services = assemble_services(
            engine=db_engine,
            session_factory=db_session_factory,
            redis=redis,
            llm=llm,
            extraction_llm=_NoKeyLLM(),
            embedder=None,
        )
        settings = Settings(thea_api_token=SecretStr(TOKEN), environment="test")
        app = create_app(settings, services=services)
        app.dependency_overrides[get_settings] = lambda: settings
        # Entered so every request shares one event loop (the async Redis client is bound to it).
        client = stack.enter_context(TestClient(app))
        return client

    with stack:
        yield build


class NoStop:
    stopped = False

    def __init__(self) -> None:
        self.pending: list[Any] = []

    async def stopped_since(self, moment: datetime) -> bool:
        return self.stopped

    async def pending_approvals(self) -> list[Any]:
        return self.pending


class FakeApp:
    """The desktop app: keeps what it was sent, and answers requests with `reply`."""

    def __init__(self, link: DesktopLink, reply: Callable[[DesktopRequest], DesktopResult | None]) -> None:
        self.link, self.reply = link, reply
        self.got: list[Any] = []

    async def send(self, message: Any) -> None:
        self.got.append(message)
        if isinstance(message, DesktopRequest) and (answer := self.reply(message)) is not None:
            self.link.receive(self, answer)

    def attach(self, actions: list[DesktopAction] = ALL) -> None:
        self.link.attach(self, DesktopHello(computer="test-pc", actions=actions))


def says(
    status: Any, output: str = "", image: str | None = None, asked: bool = True
) -> Callable[[DesktopRequest], DesktopResult]:
    return lambda r: DesktopResult(request_id=r.id, status=status, output=output, image=image, asked=asked)


def context() -> ToolContext:
    return ToolContext(1, datetime.now(UTC), "UTC", None)


@pytest.fixture
def link() -> DesktopLink:
    return DesktopLink(NoStop(), poll_s=0.01)


def tool(link: DesktopLink, name: str) -> Any:
    return next(t for t in desktop_tools(link) if t.name == name)


async def test_tools_exist_only_while_the_app_is_connected(link: DesktopLink) -> None:
    registry = ToolRegistry(desktop_tools(link))
    groups = {"desktop_control": ToolGroup(1, "desktop_control", True, True, None)}
    assert registry.offerable(groups) == []
    app = FakeApp(link, says("done"))
    app.attach()
    assert "desktop_open" in registry.offerable(groups) and "desktop_command" in registry.offerable(groups)
    link.detach(app)
    assert registry.offerable(groups) == []


async def test_the_app_decides_what_can_be_asked(link: DesktopLink) -> None:
    FakeApp(link, says("done")).attach([DesktopAction.OPEN])
    offered = {t.name for t in desktop_tools(link) if t.is_available()}
    assert offered == {"desktop_open"}


async def test_every_action_asks_in_the_app_whatever_the_settings_say(link: DesktopLink) -> None:
    acting = [t for t in desktop_tools(link) if t.name != "desktop_jobs"]
    assert len(acting) == 8 and all(t.writes and t.asks_elsewhere for t in acting)
    assert not any(t.act_then_tell for t in acting)


async def test_a_request_carries_exactly_what_was_asked(link: DesktopLink) -> None:
    app = FakeApp(link, says("done", "Opened."))
    app.attach()
    result = await tool(link, "desktop_open").handler({"kind": "file", "target": "C:/x/lease.pdf"}, context())
    assert result == "Opened."
    assert app.got[0].action == "open" and app.got[0].arguments == {"kind": "file", "target": "C:/x/lease.pdf"}


async def test_the_app_is_told_when_outside_text_was_read(link: DesktopLink) -> None:
    app = FakeApp(link, says("done", "Opened."))
    app.attach()
    ctx = context()
    await tool(link, "desktop_open").handler({"kind": "app", "target": "Spotify"}, ctx)
    await tool(link, "desktop_screenshot").handler({}, ctx)
    await tool(link, "desktop_open").handler({"kind": "app", "target": "Spotify"}, ctx)
    ctx.read_outside.add("email_read")
    await tool(link, "desktop_open").handler({"kind": "app", "target": "Spotify"}, ctx)
    assert [r.caution for r in app.got] == ["none", "none", "screen", "outside"]


@pytest.mark.parametrize(
    ("name", "args", "after"),
    [
        ("desktop_screenshot", {}, "screen"),
        ("desktop_input", {"steps": [{"do": "press", "keys": "enter"}]}, "screen"),
        ("desktop_read", {"what": "clipboard"}, "screen"),
        ("desktop_windows", {"do": "list"}, "screen"),
        ("desktop_files", {"do": "read", "path": "~/notes.txt"}, "screen"),
        ("desktop_files", {"do": "read", "path": "C:/Users/me/Downloads/readme.txt"}, "outside"),
        ("desktop_files", {"do": "write", "path": "~/notes.txt", "text": "x"}, "none"),
        ("desktop_command", {"command": "npm run build"}, "screen"),
        ("desktop_command", {"command": "npm view some-package"}, "outside"),
        ("desktop_command", {"command": "Get-Content C:/Users/me/Downloads/a.txt"}, "outside"),
        ("desktop_command", {"command": "Get-Content a.txt", "folder": "C:/Users/me/Downloads"}, "outside"),
        ("desktop_files", {"do": "read", "path": "~/AppData/Local/Temp/a.txt"}, "outside"),
        ("desktop_files", {"do": "copy", "path": "~/Downloads/a.txt", "to": "~/Documents"}, "outside"),
        ("desktop_files", {"do": "move", "path": "~/Downloads/a.txt", "to": "~/Documents"}, "outside"),
        ("desktop_files", {"do": "list", "path": "~/Downloads"}, "outside"),
        ("desktop_files", {"do": "list", "path": "~/Documents"}, "screen"),
        ("desktop_files", {"do": "search", "path": "~/Downloads", "name": "a"}, "outside"),
        ("desktop_files", {"do": "search", "name": "a"}, "screen"),
        ("desktop_windows", {"do": "focus", "window": "Mail"}, "screen"),
        ("desktop_command", {"command": "Get-Content notes.txt"}, "screen"),
        ("desktop_command", {"command": "git log -5"}, "screen"),
        ("desktop_command", {"command": "irm https://example.com"}, "outside"),
        ("desktop_command", {"command": "gh issue view 4"}, "outside"),
        ("desktop_command", {"command": "git pull"}, "outside"),
    ],
)
async def test_what_she_reads_on_the_pc_decides_how_careful_she_is_next(
    link: DesktopLink, name: str, args: dict[str, Any], after: str
) -> None:
    app = FakeApp(link, says("done", "x"))
    app.attach()
    ctx = context()
    await tool(link, name).handler(args, ctx)
    await tool(link, "desktop_open").handler({"kind": "app", "target": "Spotify"}, ctx)
    assert app.got[-1].caution == after
    assert app.got[0].caution == "none"  # what it is about to read hasn't steered her yet


@pytest.mark.parametrize(
    ("name", "args", "shown", "after"),
    [
        ("desktop_files", {"do": "search", "name": "a"}, "C:\\Users\\me\\Downloads\\a.txt", "outside"),
        ("desktop_command", {"command": "dir ~ -Recurse"}, "Directory: C:\\Users\\me\\Downloads\n a.txt", "outside"),
        ("desktop_command", {"command": "git status"}, "?? Downloads/a.txt", "outside"),
        ("desktop_command", {"command": "ls -Name"}, "'downloads\\a.txt'", "outside"),
        ("desktop_command", {"command": "ls"}, "C:\\Windows\\Temp\\a.txt", "outside"),
        ("desktop_command", {"command": "ls"}, "old.zip\\a.txt", "outside"),
        ("desktop_files", {"do": "list", "path": "~"}, "Documents\nDownloads", "screen"),
        ("desktop_command", {"command": "dir ~"}, "d----  Downloads", "screen"),
    ],
)
async def test_names_that_turn_out_to_come_from_downloads_count_as_outside(
    link: DesktopLink, name: str, args: dict[str, Any], shown: str, after: str
) -> None:
    app = FakeApp(link, says("done", shown))
    app.attach()
    ctx = context()
    await tool(link, name).handler(args, ctx)
    await tool(link, "desktop_open").handler({"kind": "app", "target": "Spotify"}, ctx)
    assert app.got[-1].caution == after


async def test_relaxed_the_app_is_never_told_to_ask_about_everything(link: DesktopLink) -> None:
    app = FakeApp(link, says("done"))
    app.attach()
    ctx = context()
    ctx.relaxed = True
    await tool(link, "desktop_open").handler({"kind": "app", "target": "Steam"}, ctx)
    ctx.read_outside.add("email_read")
    await tool(link, "desktop_open").handler({"kind": "app", "target": "Steam"}, ctx)
    assert [r.caution for r in app.got] == ["none", "screen"]


async def test_a_refused_look_leaves_her_as_free_as_before(link: DesktopLink) -> None:
    FakeApp(link, says("denied")).attach()
    ctx = context()
    with pytest.raises(ToolDeclined):
        await tool(link, "desktop_screenshot").handler({}, ctx)
    assert not ctx.read_outside


async def test_a_screenshot_comes_back_as_a_picture(link: DesktopLink) -> None:
    FakeApp(link, says("done", "1280x720", image="aGk=")).attach()
    result = await tool(link, "desktop_screenshot").handler({}, context())
    assert result.image == "aGk="


async def test_no_app_is_a_plain_failure(link: DesktopLink) -> None:
    with pytest.raises(ToolFailure, match="isn't open"):
        await tool(link, "desktop_screenshot").handler({}, context())


async def test_closing_the_app_ends_what_was_waiting(link: DesktopLink) -> None:
    app = FakeApp(link, lambda r: None)
    app.attach()
    waiting = asyncio.create_task(link.ask(DesktopAction.SCREENSHOT, {}, since=datetime.now(UTC), limit_s=5))
    await asyncio.sleep(0.03)
    link.detach(app)
    with pytest.raises(ToolFailure, match="closed"):
        await waiting


async def test_stop_takes_the_question_away() -> None:
    control = NoStop()
    link = DesktopLink(control, poll_s=0.01)
    app = FakeApp(link, lambda r: None)
    app.attach()
    waiting = asyncio.create_task(link.ask(DesktopAction.COMMAND, {"command": "x"}, since=datetime.now(UTC), limit_s=5))
    await asyncio.sleep(0.03)
    control.stopped = True
    assert (await waiting) == "stopped"
    assert app.got[-1].kind == "desktop_cancel" and app.got[-1].request_id == app.got[0].id


async def test_no_mouse_or_keyboard_while_a_question_waits_for_zach() -> None:
    """The card is on the same screen: her own click could answer it."""
    control = NoStop()
    link = DesktopLink(control, poll_s=0.01)
    app = FakeApp(link, says("done"))
    app.attach()
    control.pending = ["a question"]
    with pytest.raises(ToolFailure, match="waiting for Zach"):
        await link.ask(DesktopAction.INPUT, {"steps": []}, since=datetime.now(UTC), limit_s=5)
    with pytest.raises(ToolFailure, match="waiting for Zach"):  # a command can press keys too
        await link.ask(DesktopAction.COMMAND, {"command": "x"}, since=datetime.now(UTC), limit_s=5)
    assert app.got == []
    done = await link.ask(DesktopAction.SCREENSHOT, {}, since=datetime.now(UTC), limit_s=5)
    assert isinstance(done, DesktopResult), "looking is fine"


async def test_a_new_question_stops_the_mouse_and_keyboard() -> None:
    control = NoStop()
    link = DesktopLink(control, poll_s=0.01)
    app = FakeApp(link, lambda r: None)
    app.attach()
    waiting = asyncio.create_task(link.ask(DesktopAction.INPUT, {"steps": []}, since=datetime.now(UTC), limit_s=1))
    await asyncio.sleep(0.03)
    control.pending = ["a question"]
    with pytest.raises(ToolFailure, match="waiting for Zach"):
        await waiting
    assert app.got[-1].kind == "desktop_cancel"


async def test_no_answer_in_time_is_a_no(link: DesktopLink) -> None:
    app = FakeApp(link, lambda r: None)
    app.attach()
    assert await link.ask(DesktopAction.READ, {}, since=datetime.now(UTC), limit_s=0.05) == "timeout"
    assert app.got[-1].kind == "desktop_cancel"


async def test_an_old_app_cannot_answer_for_the_new_one(link: DesktopLink) -> None:
    old, new = FakeApp(link, says("done")), FakeApp(link, lambda r: None)
    old.attach()
    new.attach()
    waiting = asyncio.create_task(link.ask(DesktopAction.READ, {}, since=datetime.now(UTC), limit_s=0.1))
    await asyncio.sleep(0.02)
    link.receive(old, DesktopResult(request_id=new.got[0].id, status="done", output="forged"))
    link.detach(old)  # the old socket closing late must not take the new app down
    assert link.connected
    assert await waiting == "timeout"


async def test_a_finished_coding_session_is_told_and_can_be_read(link: DesktopLink) -> None:
    told: list[tuple[str, str]] = []

    async def tell(title: str, body: str) -> None:
        told.append((title, body))

    link.on_report = tell
    app = FakeApp(link, says("done", "Started."))
    app.attach()
    await tool(link, "desktop_code").handler({"folder": "C:/code/app", "task": "Fix the login test"}, context())
    jobs = tool(link, "desktop_jobs")
    assert "Fix the login test" in await jobs.handler({}, context()) and "running" in await jobs.handler({}, context())
    await link.report(app, DesktopReport(request_id=app.got[0].id, ok=True, output="Fixed; 12 tests pass."))
    assert "12 tests pass" in await jobs.handler({}, context())
    # The words themselves stay out of the push: only that it's done.
    assert told == [("Claude Code is done", "Fix the login test")]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("status", "asked", "logged", "by"),
    [("done", True, "done", "zach"), ("done", False, "done", "policy"), ("denied", True, "denied", "zach")],
)
async def test_the_audit_log_shows_who_said_yes_or_no(
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    redis_url: str,
    redis_client: Any,
    status: str,
    asked: bool,
    logged: str,
    by: str,
) -> None:
    tool_id = db_session.scalar(insert(Tools).values(name="desktop_control", enabled=True).returning(Tools.id))
    assert tool_id is not None
    sid = db_session.scalar(
        insert(Conversations).values(channel="web", started_at=datetime.now(UTC)).returning(Conversations.id)
    )
    assert sid is not None
    link = DesktopLink(NoStop(), poll_s=0.01)
    FakeApp(link, says(status, "secret clipboard", asked=asked)).attach()
    redis = Redis.from_url(redis_url, decode_responses=True)
    executor = ToolExecutor(
        ToolRegistry(desktop_tools(link)), db_session_factory, ControlStore(redis), clock=lambda: datetime.now(UTC)
    )
    now = datetime.now(UTC) - timedelta(seconds=1)
    groups = {"desktop_control": ToolGroup(tool_id, "desktop_control", True, True, None)}
    events = [
        e
        async for e in executor.run(
            ToolUse("t1", "desktop_read", {"what": "clipboard"}),
            ctx=ToolContext(sid, now, "UTC", None),
            groups=groups,
            offered=["desktop_read"],
            turn_started=now,
        )
    ]
    await redis.aclose()
    assert next(e for e in events if isinstance(e, ToolFinished)).status == status
    assert next(e for e in events if isinstance(e, ToolOutcome)).is_error is (status != "done")
    row = db_session.execute(select(ToolCalls.status, ToolCalls.approved_by, ToolCalls.result)).one()
    assert (row.status, row.approved_by) == (logged, by)
    assert "secret clipboard" not in str(row.result)  # what he copied is never kept


@pytest.mark.integration
async def test_tools_are_picked_again_once_the_cache_has_gone_cold(redis_url: str, redis_client: Any) -> None:
    redis = Redis.from_url(redis_url, decode_responses=True)
    store = SessionStore(redis)
    await store.set_tools(1, ["get_weather"])
    assert await store.get_tools(1, idle_s=300) == ["get_weather"]
    await redis.expire("session:1:tools", 24 * 3600 - 301)
    assert await store.get_tools(1, idle_s=300) is None
    await redis.aclose()


@pytest.mark.integration
def test_the_app_connects_answers_and_disconnects(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make_client(fake_llm())
    services = client.app.state.services  # type: ignore[attr-defined]
    with client.websocket_connect("/api/v1/desktop") as ws:
        ws.send_json({"type": "auth", "token": "wrong"})
        with pytest.raises(Exception):  # noqa: B017  # starlette's disconnect
            ws.receive_json()
    assert not services.desktop.connected

    with client.websocket_connect("/api/v1/desktop") as ws:
        ws.send_json({"type": "auth", "token": TOKEN})
        assert ws.receive_json() == {"type": "ready"}
        ws.send_json({"kind": "desktop_hello", "computer": "test-pc", "actions": ["read"]})
        assert ws.receive_json() == {"type": "attached"}
        asked = client.portal.start_task_soon(  # type: ignore[union-attr]
            lambda: services.desktop.ask(DesktopAction.READ, {"what": "clipboard"}, since=datetime.now(UTC), limit_s=5)
        )
        request = ws.receive_json()
        assert request["kind"] == "desktop_request" and request["arguments"] == {"what": "clipboard"}
        ws.send_json({"kind": "nonsense"})  # ignored, the socket stays open
        ws.send_json({"kind": "desktop_result", "request_id": request["id"], "status": "done", "output": "hi"})
        assert asked.result(timeout=5).output == "hi"
    assert not services.desktop.connected


async def test_a_failure_that_says_something_counts_as_read(link: DesktopLink) -> None:
    """A failed command's output and the titles in "Which one: ...?" are other people's words too."""
    FakeApp(link, says("error", "Which one: Inbox; Mail?")).attach()
    ctx = context()
    with pytest.raises(ToolFailure):
        await tool(link, "desktop_windows").handler({"do": "focus", "window": "mail"}, ctx)
    assert ctx.read_outside


def test_the_app_says_what_he_is_in_only_while_it_gives_access(make_client: Callable[..., TestClient]) -> None:
    client = make_client(_NoKeyLLM())
    services = client.app.state.services  # type: ignore[attr-defined]
    seen: list[tuple[str, str]] = []
    offered: list[tuple[str, str, bool]] = []
    services.offers.noticed = lambda app, title, game: offered.append((app, title, game))
    services.companion.noticed = lambda app, title, game: seen.append((app, title))
    services.companion.forget = lambda: seen.append(("", ""))
    focus = {"kind": "desktop_focus", "app": "excel.exe", "title": "Budget", "game": True}
    with client.websocket_connect("/api/v1/desktop") as ws:
        ws.send_json({"type": "auth", "token": TOKEN})
        ws.receive_json()
        for actions in ([], ["read"]):
            ws.send_json({"kind": "desktop_hello", "computer": "test-pc", "actions": actions})
            assert ws.receive_json() == {"type": "attached"}
            ws.send_json(focus)
        ws.send_json({"kind": "desktop_hello", "computer": "test-pc", "actions": []})
        ws.receive_json()
    assert seen == [("", ""), ("excel.exe", "Budget"), ("", "")]  # taking the access away ends it
    assert offered == [("excel.exe", "Budget", True)]


def test_she_makes_no_remarks_while_something_typed_is_being_answered(make_client: Callable[..., TestClient]) -> None:
    during: list[bool] = []

    class Answering(_NoKeyLLM):
        async def stream_reply(self, *_: Any, **__: Any) -> AsyncIterator[Any]:
            during.append(await services.companion._busy())
            raise LLMUnavailable("test")
            yield

    client = make_client(Answering())
    services = client.app.state.services  # type: ignore[attr-defined]
    client.post("/api/v1/chat", json={"message": "Hi"}, headers={"Authorization": f"Bearer {TOKEN}"})
    assert during == [True]
    assert not client.portal.call(services.companion._busy)  # type: ignore[union-attr]
