"""Saying yes or no to what she's asking, out loud or typed (ADR 0025)."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.api.v1 import phone, room_turns
from thea_agent.api.v1.schemas import StreamApproval, StreamDelta
from thea_agent.channels.desktop import DesktopLink
from thea_agent.channels.voice import RoomVoice, VoiceClient
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.main import create_app
from thea_agent.runtime.answers import Answers, meaning
from thea_contracts import DesktopAction, DesktopAnswer, DesktopAsking, DesktopHello, DesktopRequest, DesktopResult
from thea_db.control_store import ControlStore, PendingApproval
from thea_db.models.thea import Config, Tools

NOW = datetime(2026, 12, 25, 18, 0, tzinfo=UTC)
AUTH = {"Authorization": "Bearer t"}


@pytest.mark.parametrize(
    ("said", "meant"),
    [
        ("Yes.", "yes"),
        ("yeah, go ahead", "yes"),
        ("Yep, do it, THEA!", "yes"),
        ("sure", "yes"),
        ("Okay.", "yes"),
        ("yes please", "yes"),
        ("yes, run it", "yes"),
        ("Yes that was me, go ahead", "yes"),
        ("No.", "no"),
        ("nope", "no"),
        ("no thanks", "no"),
        ("don't do that", "no"),
        ("No, don\u2019t.", "no"),
        ("not now", "no"),
        ("no, open the other one instead", "no, but"),
        ("don't send it to Sam, send it to Alex", "no, but"),
        ("yes or no?", None),
        ("yeah no", None),
        ("yes and also delete the rest", None),
        ("is that okay", None),
        ("okay what's on today", None),
        ("run it", None),
        ("nothing much", None),
        ("", None),
    ],
)
def test_only_a_plain_yes_is_a_yes(said: str, meant: str | None) -> None:
    assert meaning(said) == meant


class App:
    def __init__(self) -> None:
        self.got: list[Any] = []
        self.first = asyncio.Event()

    async def send(self, message: Any) -> None:
        self.got.append(message)
        self.first.set()


@pytest.fixture
async def control(redis_url: str, redis_client: Any) -> AsyncIterator[ControlStore]:
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    yield ControlStore(redis)
    await redis.aclose()


async def ask(control: ControlStore, id: str = "a", tool: str = "email_send", age_s: float = 20) -> None:
    expires = NOW + timedelta(seconds=120 - age_s)
    await control.open_approval(PendingApproval(id, 1, tool, "Email Sam", {}, expires))


def answers(control: ControlStore, link: DesktopLink | None = None) -> Answers:
    return Answers(control, link or DesktopLink(control), lambda: NOW)


@pytest.mark.integration
async def test_a_yes_and_a_no_settle_what_is_waiting(control: ControlStore) -> None:
    a = answers(control)
    assert await a.settle("yes") is None  # nothing was asked
    await ask(control, "a")
    assert await a.settle("what does it say?") is None
    assert await a.settle("yes") == "yes"
    assert await control.decision("a") == "approved"
    await ask(control, "b")
    assert await a.settle("no") == "no"
    await ask(control, "c")
    assert await a.settle("no, send it to Alex") == "no, but"
    assert [await control.decision(i) for i in "bc"] == ["denied", "denied"]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("speaker", "over_her", "settled", "decision"),
    [
        ("owner", False, "yes", "approved"),
        ("owner", True, "yes", "approved"),
        (None, False, "yes", "approved"),
        (None, True, "ignored", None),  # may be her own voice
        ("other", False, "ignored", None),
        ("unclear", False, "who", None),
    ],
)
async def test_a_yes_has_to_be_his(
    control: ControlStore, speaker: Any, over_her: bool, settled: str, decision: str | None
) -> None:
    await ask(control)
    assert await answers(control).settle("yes", speaker=speaker, over_her=over_her) == settled
    assert await control.decision("a") == decision


@pytest.mark.integration
async def test_anyone_can_say_no(control: ControlStore) -> None:
    await ask(control)
    assert await answers(control).settle("no", speaker="other") == "no"
    assert await control.decision("a") == "denied"


@pytest.mark.integration
async def test_a_lock_needs_a_voice_she_knows(control: ControlStore) -> None:
    await ask(control, tool="home_secure")
    assert await answers(control).settle("yes") == "tap"
    assert await answers(control).settle("yes", speaker="owner") == "yes"


@pytest.mark.integration
async def test_a_yes_never_picks_between_two_or_lands_on_one_that_just_appeared(control: ControlStore) -> None:
    await ask(control, "a", age_s=0.2)
    assert await answers(control).settle("yes") is None
    await ask(control, "a")
    await ask(control, "b")
    assert await answers(control).settle("yes") == "several"
    assert await control.decision("a") is None and await control.decision("b") is None


@pytest.mark.integration
async def test_the_question_on_the_pc_can_be_answered_too(control: ControlStore) -> None:
    clock = [0.0]
    link = DesktopLink(control, poll_s=0.01, monotonic=lambda: clock[0])
    said: list[str] = []
    link.on_asking = said.append
    app = App()
    link.attach(app, DesktopHello(computer="pc", actions=list(DesktopAction)))
    turn = asyncio.create_task(link.ask(DesktopAction.COMMAND, {"command": "x"}, since=datetime.now(UTC), limit_s=5))
    await app.first.wait()
    [request] = app.got
    assert isinstance(request, DesktopRequest)
    a = answers(control, link)
    assert await a.settle("yes") is None  # it only asks when the app says so
    link.asking(App(), DesktopAsking(request_id=request.id, title="Not this app"))
    assert said == []
    link.asking(app, DesktopAsking(request_id=request.id, title="Run this command?"))
    assert said == ["Run this command?"]
    clock[0] = 5.0
    assert await a.settle("yes") == "yes"
    answer = app.got[-1]
    assert isinstance(answer, DesktopAnswer) and (answer.request_id, answer.yes) == (request.id, True)
    link.receive(app, DesktopResult(request_id=request.id, status="done"))
    await turn
    assert await a.settle("yes") is None


async def test_she_says_what_she_is_asking() -> None:
    async def events() -> AsyncIterator[Any]:
        yield StreamApproval(
            approval_id="a", session_id=1, tool="email_send", summary="Email Sam.", arguments={}, expires_at=NOW
        )

    said = [e.text async for e in room_turns.with_approvals_said(events()) if isinstance(e, StreamDelta)]
    assert said == ["I need your okay on this one: Email Sam? "]  # a question, so a bare "yeah" is an answer


def test_after_an_answer_she_can_go_on_talking() -> None:
    """Whatever's said to her silences the reply she was giving; the rest of it has to be a new one."""
    voice = RoomVoice(VoiceClient("http://voice", "t"), "office", "r1")
    voice.carry_on()
    assert voice.reply_id != "r1"


# --- through the API


class Speaker:
    def __init__(self) -> None:
        self.said: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/speak":
            self.said.append(json.loads(request.content)["text"])
        if request.url.path == "/api/v1/room":
            return httpx.Response(200, json={"room": "office", "listening": True})
        return httpx.Response(200, json={"starts_in": 0.4})


@pytest.fixture
def speaker() -> Speaker:
    return Speaker()


@pytest.fixture
def client(
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    db_engine: Engine,
    redis_url: str,
    redis_client: Any,
    speaker: Speaker,
) -> Any:
    db_session.execute(insert(Config).values(name="T", default_model="big", fast_model="small", voice="v"))
    services = assemble_services(
        engine=db_engine,
        session_factory=db_session_factory,
        redis=AsyncRedis.from_url(redis_url, decode_responses=True),
        llm=_NoKeyLLM(),
        extraction_llm=_NoKeyLLM(),
        embedder=None,
        voice=VoiceClient("http://voice", "t", httpx.AsyncClient(transport=httpx.MockTransport(speaker))),
    )
    settings = Settings(thea_api_token=SecretStr("t"), environment="test")
    app = create_app(settings, services=services)
    app.dependency_overrides[get_settings] = lambda: settings
    with ExitStack() as stack:
        yield stack.enter_context(TestClient(app))


def waiting(client: TestClient, tool: str = "email_send") -> Callable[[], str | None]:
    control = client.app.state.services.control  # type: ignore[attr-defined]
    expires = datetime.now(UTC) + timedelta(seconds=60)
    approval = PendingApproval("a", 1, tool, "Email Sam", {}, expires)
    client.portal.call(control.open_approval, approval)  # type: ignore[union-attr]
    return lambda: client.portal.call(control.decision, "a")  # type: ignore[union-attr]


def hear(client: TestClient, words: str, **more: Any) -> None:
    said = {"kind": "voice_utterance", "source": "ambient", "transcript": words, "room": "office", "confidence": 1.0}
    assert client.post("/api/v1/triggers", json={**said, **more}, headers=AUTH).status_code == 202


def until(ready: Callable[[], Any]) -> None:
    deadline = time.monotonic() + 5
    while not ready():
        assert time.monotonic() < deadline, "nothing happened"
        time.sleep(0.02)


@pytest.mark.integration
def test_a_yes_in_the_room_is_the_answer_and_not_a_new_request(client: TestClient, speaker: Speaker) -> None:
    decision = waiting(client)
    hear(client, "Yeah, go ahead.", speaker="owner")
    assert decision() == "approved"
    assert client.app.state.services.answering is None and speaker.said == []  # type: ignore[attr-defined]


@pytest.mark.integration
def test_a_voice_she_cannot_place_is_asked_again(client: TestClient, speaker: Speaker) -> None:
    decision = waiting(client)
    hear(client, "yes", speaker="unclear")
    until(lambda: speaker.said)
    assert decision() is None and speaker.said[-1].endswith("?")


@pytest.mark.integration
@pytest.mark.parametrize("unsure", [{"uncalled": True}, {"addressed": 0.5}])
def test_a_yes_that_may_not_be_for_her_is_checked_and_a_no_just_counts(
    client: TestClient, speaker: Speaker, unsure: dict[str, Any]
) -> None:
    """ "Yeah" said into the phone while a question of hers is still open."""
    decision = waiting(client)
    hear(client, "Yeah.", speaker="owner", **unsure)
    until(lambda: speaker.said)
    assert decision() is None
    assert speaker.said[-1].endswith("?")
    hear(client, "No.", speaker="owner", **unsure)
    assert decision() == "denied"


@pytest.mark.integration
def test_typed_and_on_the_phone(client: TestClient) -> None:
    decision = waiting(client)

    def answer(text: str) -> Any:
        return client.post("/api/v1/approvals/answer", json={"text": text}, headers=AUTH).json()

    assert client.post("/api/v1/approvals/answer", json={"text": "yes"}).status_code == 401
    assert answer("what's it for?") == {"answer": None, "say": None}
    assert answer("yes")["answer"] == "yes" and decision() == "approved"
    decision = waiting(client)
    client.portal.call(client.app.state.services.redis.delete, "approval:a:decision")  # type: ignore
    reply = client.post("/api/v1/phone/action", json={"message": "no"}, headers=AUTH).json()["reply"]
    assert reply == phone.SETTLED["no"] and decision() == "denied"


@pytest.mark.integration
def test_the_switch_for_how_much_she_asks(client: TestClient, db_session: Session) -> None:
    def switch(**body: Any) -> Any:
        if body:
            return client.post("/api/v1/permissions", json=body, headers=AUTH).json()
        return client.get("/api/v1/permissions", headers=AUTH).json()

    assert client.get("/api/v1/permissions").status_code == 401
    assert switch() == {"relaxed": False}  # nothing set up: careful
    db_session.execute(insert(Tools).values(name="desktop_control", enabled=True, requires_confirm=True))
    assert switch() == {"relaxed": False}
    assert switch(relaxed=True) == {"relaxed": True} and switch() == {"relaxed": True}
    assert switch(relaxed=False) == {"relaxed": False}
