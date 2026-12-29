"""The dashboard's and phone's endpoints for modes, phrases, transcripts, memory editing and timings."""

import asyncio
import io
import json
import wave
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.api.v1 import phone
from thea_agent.api.v1.schemas import StreamApproval, StreamDone
from thea_agent.channels.push import Note, Notifier
from thea_agent.channels.voice import VoiceClient
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import AppServices, _NoKeyLLM, assemble_services
from thea_agent.main import create_app
from thea_agent.memory.operations import Jokes
from thea_agent.memory.transcripts import SUMMARY_FAILED, TranscriptSummary
from thea_agent.runtime import humor
from thea_agent.runtime.jobs import Job
from thea_agent.runtime.reception import AREA, SOURCE
from thea_contracts import SPEECH_SAMPLE_RATE
from thea_db.models.thea import Config, Conversations, Memories, ModeChanges
from thea_db.repositories import conversation_repo, metric_repo, mode_repo, reminder_repo

pytestmark = pytest.mark.integration
AUTH = {"Authorization": "Bearer t"}
NOW = datetime(2026, 12, 24, 18, tzinfo=UTC)


class Summarizer:
    def __init__(self) -> None:
        self.seen: list[Any] = []

    async def structured(self, request: Any, **kwargs: Any) -> Any:
        self.seen.append(request)
        return TranscriptSummary(title="Budget: Q1/plan", summary="They agreed the budget.", actions=["Send the sheet"])


@pytest.fixture
def make(
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    db_engine: Engine,
    redis_url: str,
    redis_client: Any,
    tmp_path: Path,
) -> Iterator[Callable[..., TestClient]]:
    stack = ExitStack()

    def voice(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/synthesize"):
            said = json.loads(request.content)["text"]
            if said.startswith("Broken"):
                return httpx.Response(502, json={"detail": "ElevenLabs is out of credits."})
            return httpx.Response(200, content=b"\x01\x00" * len(said))
        return httpx.Response(200, json={"room": "office", "listening": True})

    def build(llm: Any, summarizer: Any = None) -> TestClient:
        db_session.execute(
            insert(Config).values(name="T", default_model="big", fast_model="small", voice="v", is_listening=True)
        )
        services = assemble_services(
            engine=db_engine,
            session_factory=db_session_factory,
            redis=AsyncRedis.from_url(redis_url, decode_responses=True),
            llm=llm,
            extraction_llm=summarizer or _NoKeyLLM(),
            embedder=None,
            voice=VoiceClient("http://voice", "t", httpx.AsyncClient(transport=httpx.MockTransport(voice))),
            transcripts_dir=tmp_path / "Transcripts",
        )
        settings = Settings(thea_api_token=SecretStr("t"), environment="test")
        app = create_app(settings, services=services)
        app.dependency_overrides[get_settings] = lambda: settings
        client = stack.enter_context(TestClient(app))
        client.headers.update(AUTH)
        return client

    with stack:
        yield build


def test_every_new_endpoint_needs_the_token(make: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make(fake_llm([]))
    client.headers.pop("Authorization")
    for path in (
        "/mode",
        "/phrases",
        "/preferences",
        "/transcripts",
        "/timings",
        "/protocols",
        "/learned",
        "/attention",
        "/jobs",
    ):
        assert client.get(f"/api/v1{path}").status_code == 401, path
    for path in (
        "/mode",
        "/phrases",
        "/preferences",
        "/preferences/delete",
        "/phone/action",
        "/phone/talk",
        "/transcripts/start",
        "/transcripts/lines",
        "/memories",
        "/records/list",
        "/protocols/run",
        "/protocols/delete",
        "/learned/forget",
        "/attention",
        "/jobs/stop?id=x",
        "/jobs/continue?id=x",
        "/workshop/open",
        "/workshop/launch",
    ):
        assert client.post(f"/api/v1{path}", json={}).status_code == 401, path


def test_the_dashboard_switches_her_and_the_microphones_follow(
    make: Callable[..., TestClient], fake_llm: Any, db_session: Session
) -> None:
    client = make(fake_llm([]))
    assert client.get("/api/v1/mode").json() == {"mode": "active", "since": None, "recording": False}
    assert client.post("/api/v1/mode", json={"mode": "asleep"}).json()["mode"] == "asleep"
    room = client.get("/api/v1/voice/room").json()
    assert (room["listening"], room["asleep"]) == (True, True)
    client.post("/api/v1/mode", json={"mode": "off"})
    assert client.get("/api/v1/voice/room").json()["listening"] is False
    assert client.post("/api/v1/mode", json={"mode": "crashed"}).status_code == 422
    assert db_session.scalars(select(ModeChanges.changed_by)).all() == ["dashboard", "dashboard"]


def test_asleep_a_room_gets_no_answer_except_to_wake_up(
    make: Callable[..., TestClient], fake_llm: Any, db_session: Session
) -> None:
    llm = fake_llm(["It's six."])
    client = make(llm)
    client.post("/api/v1/mode", json={"mode": "asleep"})
    said = {"kind": "voice_utterance", "source": "wake_word", "room": "office", "confidence": 1.0}
    client.post("/api/v1/triggers", json={**said, "transcript": "what time is it"})
    client.post("/api/v1/triggers", json={**said, "transcript": "wake up"})
    for _ in range(100):
        if client.get("/api/v1/mode").json()["mode"] == "active":
            break
    assert client.get("/api/v1/mode").json()["mode"] == "active" and llm.calls == []


def test_the_morning_brief_is_set_and_switched_off(make: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make(fake_llm([]))
    assert client.get("/api/v1/brief").json() == {"at": None}
    assert client.post("/api/v1/brief", json={"at": "07:30"}).json() == {"at": "07:30"}
    assert client.get("/api/v1/brief").json() == {"at": "07:30"}
    assert client.post("/api/v1/brief", json={"at": "25:00"}).status_code == 422
    assert client.post("/api/v1/brief", json={"at": None}).json() == {"at": None}


def test_phrases_are_kept_and_reach_the_room(make: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make(fake_llm([]))
    body = {"phrase": "Movie time!", "request": "dim the lights", "on_button": True}
    added = client.post("/api/v1/phrases", json=body).json()
    assert client.get("/api/v1/phrases").json() == {"items": [added]}
    assert client.get("/api/v1/voice/room").json()["phrases"][0] == "movie time"
    assert client.post("/api/v1/phrases", json={"phrase": "!!", "request": "x"}).status_code == 422
    assert client.post("/api/v1/phrases/delete", params={"id": added["id"]}).json() == {"deleted": True}
    assert client.post("/api/v1/phrases/delete", params={"id": added["id"]}).status_code == 404


def test_how_he_wants_her_to_be_is_in_every_reply_until_he_drops_it(
    make: Callable[..., TestClient], fake_llm: Any
) -> None:
    llm = fake_llm(["Sure.", "Sure."])
    client = make(llm)
    added = client.post("/api/v1/preferences", json={"text": "Keep it to one sentence."}).json()
    assert client.get("/api/v1/preferences").json() == {"items": [added]}
    client.post("/api/v1/chat", json={"message": "hey there you"})
    assert "Keep it to one sentence." in llm.calls[0][0].system[0]["text"]
    assert client.post("/api/v1/preferences", json={"text": "  "}).status_code == 422
    assert client.post("/api/v1/preferences/delete", params={"id": added["id"]}).json() == {"deleted": True}
    assert client.post("/api/v1/preferences/delete", params={"id": added["id"]}).status_code == 404
    client.post("/api/v1/chat", json={"message": "hey there you"})
    assert "Keep it to one sentence." not in llm.calls[1][0].system[0]["text"]


def test_the_action_button_does_the_phrase_chosen_for_it(make: Callable[..., TestClient], fake_llm: Any) -> None:
    llm = fake_llm(["Heading out, then.", "Sure."])
    client = make(llm)
    assert client.post("/api/v1/phone/action", json={}).status_code == 409  # nothing is on the button yet
    client.post("/api/v1/phrases", json={"phrase": "Heading out", "request": "traffic to work?", "on_button": True})
    assert client.post("/api/v1/phone/action", json={}).json()["reply"] == "Heading out, then."
    assert "traffic to work?" in str(llm.calls[0][0].messages[-1])
    assert client.post("/api/v1/phone/action", json={"message": "something else"}).json()["reply"] == "Sure."


def test_what_he_says_to_the_action_button_is_answered_to_be_heard(
    make: Callable[..., TestClient], fake_llm: Any
) -> None:
    llm = fake_llm(["Sure."])
    client = make(llm)
    assert client.post("/api/v1/phone/action", json={"message": "  "}).json() == {"reply": phone.NOTHING_HEARD}
    assert llm.calls == []  # a press by accident costs nothing
    assert client.post("/api/v1/phone/action", json={"message": "hello there"}).json() == {"reply": "Sure."}
    assert "speaking out loud" in str(llm.calls[0][0])


def test_the_phone_can_get_the_answer_in_her_own_voice(make: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make(fake_llm(["**Sure.**"]))
    response = client.post("/api/v1/phone/talk", json={"message": "hello there"})
    assert (response.status_code, response.headers["content-type"]) == (200, "audio/wav")
    with wave.open(io.BytesIO(response.content)) as sound:
        assert (sound.getnchannels(), sound.getsampwidth(), sound.getframerate()) == (1, 2, SPEECH_SAMPLE_RATE)
        assert sound.getnframes() == len("Sure.")  # said without the asterisks


def test_without_her_voice_the_answer_comes_as_a_notification(
    make: Callable[..., TestClient], fake_llm: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[str] = []

    async def notify(self: Notifier, note: Note, *, ttl_s: int) -> int:
        sent.append(note.body)
        return 1

    monkeypatch.setattr(Notifier, "notify", notify)
    client = make(fake_llm(["Broken but answered."]))
    response = client.post("/api/v1/phone/talk", json={"message": "hello there"})
    assert (response.status_code, response.json()["detail"]) == (502, "ElevenLabs is out of credits.")
    assert sent == ["Broken but answered."]


AT = datetime(2026, 12, 24, 18, tzinfo=UTC)
ASKS = StreamApproval(approval_id="a", session_id=1, tool="t", summary="Send it", arguments={}, expires_at=AT)
DONE = StreamDone(session_id=1, reply="All done.", created_at=AT)


@pytest.mark.parametrize(
    ("first", "said"), [([ASKS], phone.NEEDS_APPROVAL), ([], phone.STILL_WORKING)], ids=["approval", "slow"]
)
async def test_the_phone_isnt_kept_waiting_and_gets_the_answer_later(first: list[Any], said: str) -> None:
    decided = asyncio.Event()
    sent: list[str] = []

    async def events() -> AsyncIterator[Any]:
        for event in first:
            yield event
        await decided.wait()
        yield DONE

    async def later(reply: str) -> None:
        sent.append(reply)

    tasks: set[asyncio.Task[None]] = set()
    assert await phone.answer_soon(events(), later, tasks, within_s=0.05) == said
    assert sent == [] and len(tasks) == 1
    decided.set()
    await asyncio.gather(*tasks)
    assert sent == ["All done."]


async def test_a_quick_answer_isnt_also_sent_as_a_notification() -> None:
    sent: list[str] = []

    async def events() -> AsyncIterator[Any]:
        yield DONE

    async def later(reply: str) -> None:
        sent.append(reply)

    assert await phone.answer_soon(events(), later, set(), within_s=5) == "All done." and sent == []


async def test_a_turn_that_breaks_still_answers() -> None:
    async def events() -> AsyncIterator[Any]:
        raise RuntimeError("private words")
        yield DONE

    async def later(reply: str) -> None: ...

    assert await phone.answer_soon(events(), later, set(), within_s=5) == phone.BROKE


def test_memories_are_added_and_corrected_by_hand(
    make: Callable[..., TestClient], fake_llm: Any, db_session: Session
) -> None:
    client = make(fake_llm([]))
    first = client.post("/api/v1/memories", json={"content": "Likes  tea.", "salience": 4}).json()
    assert (first["content"], first["salience"], first["source"]) == ("Likes tea.", 4, "dashboard")
    second = client.post("/api/v1/memories/update", params={"id": first["id"]}, json={"content": "Likes coffee."})
    assert second.json()["content"] == "Likes coffee." and second.json()["salience"] == 4
    old = db_session.execute(select(Memories.status, Memories.superseded_by).where(Memories.id == first["id"])).one()
    assert tuple(old) == ("superseded", second.json()["id"])
    again = client.post("/api/v1/memories/update", params={"id": first["id"]}, json={"content": "x"})
    assert again.status_code == 404  # already replaced
    assert client.post("/api/v1/memories", json={"content": "   "}).status_code == 422


def lines(client: TestClient, *said: str) -> None:
    """Sent out of order on purpose: each request travels on its own."""
    base = datetime.now(UTC)
    for i, text in reversed(list(enumerate(said))):
        body = {"text": text, "at": (base + timedelta(seconds=i)).isoformat()}
        assert client.post("/api/v1/transcripts/lines", json=body).status_code == 202


def test_the_pc_and_the_room_are_told_apart_and_nothing_is_written_twice(
    make: Callable[..., TestClient], fake_llm: Any, tmp_path: Path
) -> None:
    client = make(fake_llm([]), Summarizer())
    client.post("/api/v1/transcripts/start")
    base = datetime.now(UTC)
    for seconds, source, text in [
        (0, "computer", "Can everyone see my screen now?"),
        (1, "room", "can everyone see my screen"),  # the same words, through the speakers
        (3, "room", "Yes, we can see it."),
        (40, "room", "Can everyone see my screen now?"),  # much later: someone in the room said it
    ]:
        body = {"text": text, "source": source, "at": (base + timedelta(seconds=seconds)).isoformat()}
        assert client.post("/api/v1/transcripts/lines", json=body).status_code == 202
    client.post("/api/v1/transcripts/stop")
    [file] = (tmp_path / "Transcripts").iterdir()
    said = [line[8:] for line in file.read_text(encoding="utf-8").split("## Transcript")[1].split("\n") if line]
    assert said == ["PC: Can everyone see my screen now?", "Yes, we can see it.", "Can everyone see my screen now?"]


def test_a_transcript_is_saved_with_its_summary_and_leaves_no_memory(
    make: Callable[..., TestClient], fake_llm: Any, db_session: Session, tmp_path: Path
) -> None:
    summarizer = Summarizer()
    client = make(fake_llm([]), summarizer)
    lines(client, "not running yet")
    assert client.post("/api/v1/transcripts/start").json()["running"] is True
    assert client.get("/api/v1/voice/room").json()["recording"] is True
    assert client.get("/api/v1/mode").json()["recording"] is True
    assert client.post("/api/v1/transcripts/start").status_code == 409
    lines(client, "The budget is fine.", "# Then send\nthe sheet.")
    saved = client.post("/api/v1/transcripts/stop").json()
    [file] = (tmp_path / "Transcripts").iterdir()
    assert file.name == saved["name"] and file.name.endswith("Budget Q1 plan.md")
    text = file.read_text(encoding="utf-8")
    assert "They agreed the budget." in text and "- Send the sheet" in text and "not running yet" not in text
    assert text.index("The budget is fine.") < text.index("# Then send the sheet.")
    assert "\n# Then" not in text  # what was said can't become a heading
    assert client.get("/api/v1/voice/room").json()["recording"] is False
    status = client.get("/api/v1/transcripts").json()
    assert status["running"] is False and [i["name"] for i in status["items"]] == [file.name]
    assert client.get("/api/v1/transcripts/text", params={"name": file.name}).json()["text"] == text
    assert db_session.scalars(select(Memories.id)).all() == []


@pytest.mark.parametrize("name", ["../secret.md", "..\\secret.md", "C:/secret.md", "nothing.md", "notes.txt", ""])
def test_only_transcripts_can_be_read(
    make: Callable[..., TestClient], fake_llm: Any, tmp_path: Path, name: str
) -> None:
    client = make(fake_llm([]))
    (tmp_path / "Transcripts").mkdir()
    (tmp_path / "secret.md").write_text("x")
    (tmp_path / "Transcripts" / "notes.txt").write_text("x")
    assert client.get("/api/v1/transcripts/text", params={"name": name}).status_code == 404


def test_without_the_model_the_words_are_still_saved(
    make: Callable[..., TestClient], fake_llm: Any, tmp_path: Path
) -> None:
    client = make(fake_llm([]))
    client.post("/api/v1/transcripts/start")
    lines(client, "Keep this.")
    client.post("/api/v1/transcripts/stop")
    [file] = (tmp_path / "Transcripts").iterdir()
    assert "Keep this." in file.read_text(encoding="utf-8") and SUMMARY_FAILED in file.read_text(encoding="utf-8")


def test_nothing_said_leaves_no_file(make: Callable[..., TestClient], fake_llm: Any, tmp_path: Path) -> None:
    client = make(fake_llm([]))
    assert client.post("/api/v1/transcripts/stop").status_code == 409
    client.post("/api/v1/transcripts/start")
    assert client.post("/api/v1/transcripts/stop").json()["name"] is None
    assert not list(tmp_path.rglob("*.md"))


def test_private_mode_takes_no_transcript(make: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make(fake_llm([]))
    client.post("/api/v1/mode", json={"mode": "private"})
    answer = client.post("/api/v1/transcripts/start")
    assert answer.status_code == 409 and "rivate" in answer.json()["detail"]


def test_a_transcript_needs_an_open_microphone(
    make: Callable[..., TestClient], fake_llm: Any, db_session: Session
) -> None:
    client = make(fake_llm([]))
    db_session.execute(update(Config).values(is_listening=False))
    answer = client.post("/api/v1/transcripts/start")
    assert answer.status_code == 409 and "microphone" in answer.json()["detail"].lower()


@pytest.mark.parametrize("why", ["too long", "microphones off", "switched off", "private"])
async def test_a_forgotten_transcript_ends_by_itself(
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    redis_url: str,
    redis_client: Any,
    tmp_path: Path,
    why: str,
) -> None:
    from thea_agent.memory.transcripts import MAX_LENGTH, Transcripts
    from thea_db.transcript_store import TranscriptStore

    db_session.execute(insert(Config).values(name="T", fast_model="small", is_listening=True))
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    book = Transcripts(TranscriptStore(redis), db_session_factory, _NoKeyLLM(), tmp_path)
    await book.start(NOW)
    await book.add("Still here.", NOW + timedelta(seconds=1))
    await book.check(NOW + timedelta(minutes=5))
    assert (await book.started()) == NOW and not book.files()
    later = NOW + timedelta(minutes=6)
    if why == "too long":
        later = NOW + MAX_LENGTH
    elif why == "microphones off":
        db_session.execute(update(Config).values(is_listening=False))
    else:
        mode_repo.switch(db_session, "off" if why == "switched off" else "private", at=NOW, by="web")
        await book.add("Not for the file.", later)
    await book.check(later)
    assert (await book.started()) is None and len(book.files()) == 1
    assert "Not for the file." not in (book.read(book.files()[0].name) or "")
    await redis.aclose()


def test_each_turn_leaves_its_times_and_none_of_its_words(
    make: Callable[..., TestClient], fake_llm: Any, redis_client: Any
) -> None:
    client = make(fake_llm(["Something secret.", "Another."]))
    client.post("/api/v1/chat/stream", json={"message": "my secret question"})
    client.post("/api/v1/chat", json={"message": "again"})
    items = client.get("/api/v1/timings").json()["items"]
    assert [i["channel"] for i in items] == ["web", "web"]
    for item in items:
        stages = {s["name"]: s["ms"] for s in item["stages"]}
        assert 0 <= stages["understood"] <= stages["first words"] <= stages["done"]
    kept = json.dumps([redis_client.lrange(k, 0, -1) for k in redis_client.keys("timings*")])
    assert "secret" not in kept and "Another" not in kept


def test_the_dashboard_lists_saves_and_deletes(make: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make(fake_llm([]))

    def post(path: str, body: dict[str, Any]) -> Any:
        return client.post(f"/api/v1/records/{path}", json=body)

    saved = post("save", {"kind": "people", "fields": {"name": "Ann", "closeness": 5}})
    assert saved.status_code == 200
    groups = {g["kind"]: g for g in post("list", {}).json()["groups"]}
    assert groups["people"]["items"] == [
        {"id": saved.json()["id"], "values": [{"name": "name", "value": "Ann"}, {"name": "closeness", "value": 5}]}
    ]
    assert {"name": "birthday", "type": "date"} in groups["people"]["fields"]
    assert groups["profile"]["single"] and "finances" not in groups
    assert post("save", {"kind": "people", "fields": {"closeness": "very"}}).status_code == 422
    assert post("delete", {"kind": "people", "id": saved.json()["id"]}).status_code == 204
    assert post("delete", {"kind": "people", "id": saved.json()["id"]}).status_code == 422


def test_the_page_works_however_this_pcs_address_was_typed(make: Callable[..., TestClient], fake_llm: Any) -> None:
    ask = {"Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization"}
    client = make(fake_llm([]))
    for origin, code in (("http://127.0.0.1:3000", 200), ("http://localhost:3000", 200), ("https://evil.test", 400)):
        assert client.options("/api/v1/mode", headers={"Origin": origin, **ask}).status_code == code, origin


def test_protocols_are_started_ended_and_removed_from_the_dashboard(
    make: Callable[..., TestClient], fake_llm: Any
) -> None:
    client = make(fake_llm([]))
    listed = client.get("/api/v1/protocols").json()
    assert listed["active"] is None and {"focus", "movie night"} <= {i["name"] for i in listed["items"]}
    assert "Clear the windows away" in next(i for i in listed["items"] if i["name"] == "movie night")["steps"]
    said = client.post("/api/v1/protocols/run", json={"name": "movie night"}).json()["said"]
    assert said.startswith("Movie night")
    assert client.get("/api/v1/protocols").json()["active"] == "movie night"
    assert "end movie night" in client.get("/api/v1/voice/room").json()["phrases"]
    assert client.post("/api/v1/protocols/run", json={}).json()["said"].startswith("Back to normal")
    assert client.get("/api/v1/protocols").json()["active"] is None
    assert client.post("/api/v1/protocols/run", json={"name": "karaoke"}).status_code == 404
    assert client.post("/api/v1/protocols/delete?name=focus").json() == {"deleted": True}
    assert client.post("/api/v1/protocols/delete?name=focus").json() == {"deleted": False}


def test_what_she_learned_is_shown_and_can_be_dropped(
    make: Callable[..., TestClient], fake_llm: Any, db_session: Session
) -> None:
    client = make(fake_llm([]))
    kept: dict[str, Any] = {"area": AREA, "source": SOURCE, "day": datetime.now(UTC).date(), "tz": ZoneInfo("UTC")}
    metric_repo.add(db_session, name="remark:yes:break:evening", by=1, **kept)
    metric_repo.add(db_session, name="hearing:wrong", by=2, **kept)
    humor.learn(db_session, Jokes(landed=["the toaster union"]), datetime.now(UTC))
    found = client.get("/api/v1/learned").json()
    assert found["jokes"] == ["the toaster union"]
    assert found["wrong"] == 2 and [(r["kind"], r["answered"]) for r in found["remarks"]] == [("break", 1)]
    client.post("/api/v1/learned/forget")
    assert client.get("/api/v1/learned").json() == {"remarks": [], "wrong": 0, "missed": 0, "jokes": []}


def test_the_day_is_put_together_from_what_is_connected(
    make: Callable[..., TestClient], fake_llm: Any, db_session: Session
) -> None:
    now = datetime.now(UTC)
    reminder_repo.add(db_session, "Call the bank", now, at=now)
    client = make(fake_llm([]))
    services: AppServices = client.app.state.services  # type: ignore[attr-defined]
    assert client.portal is not None
    seen = client.portal.call(services.bookends._look, now)
    assert seen.areas["reminders"] == ["Due today or overdue: Call the bank"] and seen.tomorrow == []


def test_she_can_be_told_to_wait_for_her_name(make: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make(fake_llm([]))
    assert client.get("/api/v1/attention").json() == {
        "name_only": False,
        "bookends": True,
        "prepares": True,
        "offers": True,
        "catch_up": True,
        "routines": True,
        "looks": True,
        "finds": True,
    }
    changed = {
        "name_only": True,
        "bookends": False,
        "prepares": False,
        "offers": False,
        "catch_up": False,
        "routines": False,
        "looks": False,
        "finds": False,
    }
    client.post("/api/v1/attention", json=changed)
    assert client.get("/api/v1/attention").json() == changed
    assert client.get("/api/v1/voice/room").json()["name_only"] is True


def test_a_jobs_report_lands_once_in_the_conversation_going_on_even_when_it_cant_be_said(
    make: Callable[..., TestClient], fake_llm: Any, db_session: Session
) -> None:
    client = make(fake_llm(["The second one is the best."]))
    services: AppServices = client.app.state.services  # type: ignore[attr-defined]
    now = datetime.now(UTC)
    old = conversation_repo.create_conversation(db_session, channel="web", started_at=now)
    db_session.execute(update(Conversations).where(Conversations.id == old.id).values(ended_at=now))
    job = Job(title="Compare tents", task="compare them", session_id=old.id, careful=False, started_at=now)

    async def work() -> None:
        await services.jobs.start([job])
        await services.jobs.finished()
        await services.jobs.fire(datetime.now(UTC))  # the next look must not tell it again

    assert client.portal is not None
    client.portal.call(work)
    (shown,) = client.get("/api/v1/jobs").json()["items"]
    assert (shown["state"], shown["told"], shown["report"]) == ("done", True, "The second one is the best.")
    current = conversation_repo.latest_active_conversation(db_session, now=datetime.now(UTC), idle=timedelta(hours=1))
    assert current is not None and current.id != old.id
    assert [m.content for m in conversation_repo.list_messages(db_session, current.id)] == [shown["report"]]
    assert client.post(f"/api/v1/jobs/stop?id={job.id}").status_code == 404  # it isn't running
    assert client.post(f"/api/v1/jobs/continue?id={job.id}").status_code == 409


def test_the_workshop_needs_the_hologram(make: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make(fake_llm([]))
    answer = client.post("/api/v1/workshop/open", json={"topic": None})
    assert answer.status_code == 404 and "hologram" in answer.text
    assert client.post("/api/v1/workshop/launch", json={"opens": "C:\\x.exe"}).status_code == 404
