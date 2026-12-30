"""Spoken replies and push-to-talk through the agent, with a fake voice service."""

import asyncio
import base64
import json
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.voice import VoiceClient
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.main import create_app
from thea_agent.runtime.addressed import Meant
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.runtime.guests import UNCLEAR
from thea_db.models.identity import Profile
from thea_db.models.thea import Config

pytestmark = pytest.mark.integration
AUTH = {"Authorization": "Bearer t"}


class FakeVoice:
    def __init__(self) -> None:
        self.said: list[dict[str, Any]] = []
        self.heard: list[bytes] = []
        self.fail: httpx.Response | None = None
        self.tokens: set[str] = set()
        self.in_room: list[dict[str, Any]] = []
        self.interrupted_after: int | None = None
        self.hushed = 0
        self.room: dict[str, Any] = {"room": "office", "listening": True}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.tokens.add(request.headers.get("authorization", ""))
        if self.fail:
            return self.fail
        if request.url.path == "/api/v1/transcribe":
            self.heard.append(request.content)
            return httpx.Response(200, json={"text": "what's on today"})
        if request.url.path == "/api/v1/room":
            return httpx.Response(200, json=self.room)
        if request.url.path == "/api/v1/voiceprint":
            do = json.loads(request.content)["do"] if request.content else None
            return httpx.Response(200, json={"available": True, "learning": do == "learn", "needed": 20})
        if request.url.path == "/api/v1/room/wake":
            return httpx.Response(202)
        if request.url.path == "/api/v1/room/hush":
            self.hushed += 1
            return httpx.Response(202)
        if request.url.path == "/api/v1/speak":
            if self.interrupted_after is not None and len(self.in_room) >= self.interrupted_after:
                return httpx.Response(409, json={"detail": "interrupted"})
            self.in_room.append(json.loads(request.content))
            return httpx.Response(200, json={"starts_in": 0.4})
        self.said.append(json.loads(request.content))
        return httpx.Response(200, content=b"\x01\x02" * 3000)


@pytest.fixture
def voice() -> FakeVoice:
    return FakeVoice()


@pytest.fixture
def make_client(
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    db_engine: Engine,
    redis_url: str,
    redis_client: Any,
    voice: FakeVoice,
) -> Iterator[Callable[..., TestClient]]:
    stack = ExitStack()

    def build(llm: Any, voice_id: str | None = "voice-1") -> TestClient:
        db_session.execute(insert(Config).values(name="T", default_model="big", fast_model="small", voice=voice_id))
        services = assemble_services(
            engine=db_engine,
            session_factory=db_session_factory,
            redis=AsyncRedis.from_url(redis_url, decode_responses=True),
            llm=llm,
            extraction_llm=_NoKeyLLM(),
            embedder=None,
            voice=VoiceClient("http://voice", "t", httpx.AsyncClient(transport=httpx.MockTransport(voice))),
        )
        settings = Settings(thea_api_token=SecretStr("t"), environment="test")
        app = create_app(settings, services=services)
        app.dependency_overrides[get_settings] = lambda: settings
        return stack.enter_context(TestClient(app))

    with stack:
        yield build


def stream(client: TestClient, **body: Any) -> list[dict[str, Any]]:
    text = client.post("/api/v1/chat/stream", json={"message": "hi", **body}, headers=AUTH).text
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def test_speak_sends_audio_for_each_sentence(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    events = stream(make_client(fake_llm(["You're clear today. Dinner is at seven."])), speak=True)

    assert [(s["text"], s["voice"]) for s in voice.said] == [
        ("You're clear today.", "voice-1"),
        ("Dinner is at seven.", "voice-1"),
    ]
    assert voice.said[1]["previous_text"] == "You're clear today."
    audio = [e for e in events if e["type"] == "audio"]
    assert b"".join(base64.b64decode(e["data"]) for e in audio) == b"\x01\x02" * 6000
    assert {e["sample_rate"] for e in audio} == {24000}
    assert all(len(base64.b64decode(e["data"])) % 2 == 0 for e in audio)
    assert next(e for e in events if e["type"] == "done")["reply"] == "You're clear today. Dinner is at seven."
    assert voice.tokens == {"Bearer t"}


def test_without_speak_nothing_is_voiced(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    events = stream(make_client(fake_llm(["Hello there, you."])))
    assert voice.said == [] and all(e["type"] != "audio" for e in events)


def test_losing_her_voice_never_loses_the_reply(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    voice.fail = httpx.Response(502, json={"detail": "ElevenLabs is out of credits."})
    events = stream(make_client(fake_llm(["One is done. Two is done."])), speak=True)
    assert [e["detail"] for e in events if e["type"] == "speech_failed"] == ["ElevenLabs is out of credits."]
    assert next(e for e in events if e["type"] == "done")["reply"] == "One is done. Two is done."


def test_no_voice_chosen_says_so(make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice) -> None:
    events = stream(make_client(fake_llm(["All good here."]), voice_id=None), speak=True)
    assert [e["type"] for e in events].count("speech_failed") == 1 and voice.said == []


def test_the_fallback_reply_is_spoken_too(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    stream(make_client(fake_llm(fail=True)), speak=True)
    assert voice.said[0]["text"].startswith("I'm having trouble thinking")


def test_a_long_reply_stops_being_read_out(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    reply = " ".join(["This is a sentence of ordinary length."] * 80)
    events = stream(make_client(fake_llm([reply])), speak=True)
    assert sum(len(s["text"]) for s in voice.said) <= 1200
    assert next(e for e in events if e["type"] == "done")["reply"] == reply


def test_transcribe_passes_the_recording_on(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    response = make_client(fake_llm()).post(
        "/api/v1/voice/transcribe", content=b"recording", headers={**AUTH, "Content-Type": "audio/webm"}
    )
    assert response.json() == {"text": "what's on today", "addressed": 1.0}
    assert voice.heard == [b"recording"]


def test_transcribe_limits(make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice) -> None:
    client = make_client(fake_llm())
    audio = {**AUTH, "Content-Type": "audio/webm"}
    assert client.post("/api/v1/voice/transcribe", content=b"", headers=audio).status_code == 422
    assert client.post("/api/v1/voice/transcribe", content=b"0" * 10485761, headers=audio).status_code == 413
    assert client.post("/api/v1/voice/transcribe", content=b"x").status_code == 401
    assert voice.heard == []


def test_transcribe_when_the_voice_service_is_down(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    client = make_client(fake_llm())
    voice.fail = httpx.Response(503, json={"detail": "Still loading."})
    response = client.post("/api/v1/voice/transcribe", content=b"x", headers=AUTH)
    assert (response.status_code, response.json()["detail"]) == (503, "Still loading.")


# --- the room microphone


def hear(client: TestClient, words: str, **more: Any) -> Any:
    said = {"kind": "voice_utterance", "source": "wake_word", "transcript": words, "room": "office", "confidence": 1.0}
    return client.post("/api/v1/triggers", json={**said, **more}, headers=AUTH)


def until(ready: Callable[[], Any]) -> None:
    deadline = time.monotonic() + 5
    while not ready():
        assert time.monotonic() < deadline, "nothing happened"
        time.sleep(0.02)


def test_words_from_a_room_are_answered_in_that_room(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm(["You're clear today. Dinner is at seven."])
    client = make_client(llm)
    assert hear(client, "what's on today?").status_code == 202
    until(lambda: len(voice.in_room) == 2)

    assert [(s["text"], s["rooms"], s["voice"]) for s in voice.in_room] == [
        ("You're clear today.", ["office"], "voice-1"),
        ("Dinner is at seven.", ["office"], "voice-1"),
    ]
    assert len({s["reply_id"] for s in voice.in_room}) == 1 and voice.in_room[0]["reply_id"]
    [(request, options)] = llm.calls
    assert "speaking out loud" in request.system[1]["text"] and "in the office" in request.system[1]["text"]
    until(lambda: len(client.get("/api/v1/session", headers=AUTH).json().get("messages", [])) == 2)


def test_talking_over_her_ends_the_speech_but_keeps_the_reply(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    voice.interrupted_after = 1
    client = make_client(fake_llm(["One is done now. Two is done now. Three is done now."]))
    hear(client, "how is it going?")
    until(lambda: len(client.get("/api/v1/session", headers=AUTH).json().get("messages", [])) == 2)
    assert len(voice.in_room) == 1


def test_words_that_were_probably_not_for_her_are_ignored(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm()
    client = make_client(llm)
    assert hear(client, "ugh, this bug", source="ambient", addressed=0.6).status_code == 202
    time.sleep(0.2)
    assert llm.calls == []


def test_what_the_camera_noticed_is_taken_as_a_label(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make_client(fake_llm())
    event = {"kind": "vision_event", "label": "came", "holding": ["backpack"]}
    assert client.post("/api/v1/triggers", json=event, headers=AUTH).status_code == 202
    assert client.post("/api/v1/triggers", json={**event, "label": "a man"}, headers=AUTH).status_code == 422


def test_her_eyes_are_switched_and_lent_from_the_app(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make_client(fake_llm())
    assert client.get("/api/v1/eyes").status_code == 401
    state = client.get("/api/v1/eyes", headers=AUTH).json()
    assert (state["on"], state["watching"], state["seen"]) == (False, False, [])
    state = client.post("/api/v1/eyes", json={"on": True}, headers=AUTH).json()
    assert state["on"] and not state["watching"] and state["problem"]
    assert client.post("/api/v1/eyes/hands", json={"on": True}, headers=AUTH).status_code == 200
    assert client.post("/api/v1/eyes/forget", headers=AUTH).json() == {"deleted": True}


def test_the_listening_switch(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make_client(fake_llm())
    assert client.get("/api/v1/voice/room", headers=AUTH).json()["listening"] is False  # off until switched on
    assert client.post("/api/v1/voice/listening", json={"on": True}, headers=AUTH).status_code == 200
    settings = client.get("/api/v1/voice/room", headers=AUTH).json()
    assert (settings["listening"], settings["wake_word"]) == (True, None)
    status = client.get("/api/v1/voice/status", headers=AUTH).json()
    assert (status["on"], status["room"], status["listening"], status["problem"]) == (True, "office", True, None)
    assert client.get("/api/v1/voice/room").status_code == 401


def test_the_room_says_why_she_waits_for_her_name(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    client = make_client(fake_llm())
    voice.room = {"room": "office", "listening": True, "needs_name": "call", "call": "Discord"}
    status = client.get("/api/v1/voice/status", headers=AUTH).json()
    assert (status["needs_name"], status["call"]) == ("call", "Discord")


def test_the_room_status_survives_a_missing_voice_service(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    client = make_client(fake_llm())
    voice.fail = httpx.Response(503, json={"detail": "x"})
    status = client.get("/api/v1/voice/status", headers=AUTH).json()
    assert status["room"] is None and status["problem"]


def test_being_heard_in_a_room_says_where_they_are(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice, redis_client: Any
) -> None:
    client = make_client(fake_llm())
    hear(client, "hello there")
    until(lambda: redis_client.get("presence"))
    assert json.loads(redis_client.get("presence"))["room"] == "office"


def test_stop_also_covers_a_question_still_waiting_its_turn(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm()
    client = make_client(llm)
    services = client.app.state.services  # type: ignore[attr-defined]
    client.portal.call(services.room_turn.acquire)  # type: ignore[union-attr]  # someone else is being answered
    hear(client, "and what about tomorrow?")
    client.post("/api/v1/stop", headers=AUTH)
    client.portal.call(services.room_turn.release)  # type: ignore[union-attr]
    until(lambda: not services.background)
    assert llm.calls == [] and voice.in_room == []


def live(ws: Any, last: str) -> list[dict[str, Any]]:
    """Live events up to and including the first of type `last`."""
    seen: list[dict[str, Any]] = []
    while not seen or seen[-1]["type"] != last:
        frame = ws.receive_json()
        assert frame["type"] == "live"
        seen.append(frame["event"])
    return seen


def test_a_room_conversation_shows_on_every_open_screen(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    client = make_client(fake_llm(["You're clear today."]))
    with client.websocket_connect("/api/v1/ws") as desk, client.websocket_connect("/api/v1/ws") as phone:
        for ws in (desk, phone):
            ws.send_json({"type": "auth", "token": "t"})
            assert ws.receive_json()["type"] == "ready"
        state = {"room": "office", "state": "hearing"}
        assert client.post("/api/v1/voice/activity", json=state, headers=AUTH).status_code == 202
        hear(client, "what's on today?")
        for ws in (desk, phone):
            events = live(ws, "done")
            assert events[0] == {"type": "room", **state}
            assert events[1]["type"] == "heard" and events[1]["text"] == "what's on today?"
            assert "".join(e["text"] for e in events if e["type"] == "delta").strip() == "You're clear today."
            assert "audio" not in {e["type"] for e in events}


def test_adding_to_a_request_replaces_the_answer_being_thought_up(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm(["Opening it.", "Both, then."])
    slow, original = {"on": True}, llm.stream_reply

    async def stream_reply(*args: Any, **kwargs: Any) -> Any:
        first = slow.pop("on", False)
        async for event in original(*args, **kwargs):
            if first:
                await asyncio.sleep(30)
            yield event

    llm.stream_reply = stream_reply
    client = make_client(llm)
    careful: list[bool] = []
    run = client.app.state.services.runner.run  # type: ignore[attr-defined]

    def noting(*args: Any, **kwargs: Any) -> Any:
        careful.append(kwargs["unsure"])
        return run(*args, **kwargs)

    client.app.state.services.runner.run = noting  # type: ignore[attr-defined]
    hear(client, "open Spotify", over_her=True)
    until(lambda: len(llm.calls) == 1)
    hear(client, "and play something quiet", continues=True)
    until(lambda: [s["text"] for s in voice.in_room] == ["Both, then."])
    assert careful == [True, True]  # adding to words that may be hers doesn't make them his
    asked = llm.calls[-1][0].messages[-1]["content"]
    assert asked == "open Spotify\n\nand play something quiet"


def test_adding_to_words_that_may_not_be_for_her_keeps_both_parts(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm(["Opening it.", "Both, then."])
    slow, original = {"on": True}, llm.stream_reply

    async def stream_reply(*args: Any, **kwargs: Any) -> Any:
        if slow.pop("on", False):
            llm.calls.append((args[0], kwargs))
            await asyncio.sleep(30)
        async for event in original(*args, **kwargs):
            yield event

    llm.stream_reply = stream_reply
    client = make_client(llm)
    uncalled(client, "open Spotify")
    until(lambda: len(llm.calls) == 1)
    hear(client, "and play something quiet", speaker="owner", continues=True)
    until(lambda: voice.in_room)
    until(lambda: not client.app.state.services.background)  # type: ignore[attr-defined]
    session = client.get("/api/v1/session", headers=AUTH).json()
    assert session["messages"][0]["content"] == "open Spotify\n\nand play something quiet"
    assert [m["role"] for m in session["messages"]] == ["user", "assistant"]


def test_the_app_wakes_the_room(make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice) -> None:
    client = make_client(fake_llm())
    assert client.post("/api/v1/voice/wake", headers=AUTH).status_code == 202
    voice.fail = httpx.Response(409, json={"detail": "The room isn't listening."})
    assert client.post("/api/v1/voice/wake", headers=AUTH).status_code == 409


def test_a_remark_is_said_only_in_a_room_that_is_listening(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    client = make_client(fake_llm())
    say = client.app.state.services.companion._say  # type: ignore[attr-defined]
    assert client.portal.call(say, "Third spreadsheet today.") is True  # type: ignore[union-attr]
    assert [(s["text"], s["rooms"]) for s in voice.in_room] == [("Third spreadsheet today.", ["office"])]
    voice.fail = httpx.Response(503, json={"detail": "no"})
    assert client.portal.call(say, "Again.") is False  # type: ignore[union-attr]


def test_remarks_have_a_switch(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make_client(fake_llm())
    assert client.get("/api/v1/remarks").status_code == 401
    assert client.get("/api/v1/remarks", headers=AUTH).json() == {"on": True}
    assert client.post("/api/v1/remarks", json={"on": False}, headers=AUTH).json() == {"on": False}
    assert client.get("/api/v1/remarks", headers=AUTH).json() == {"on": False}


def settled(client: TestClient) -> None:
    until(lambda: not client.app.state.services.background)  # type: ignore[attr-defined]


def add_secrets(db_session: Session) -> None:
    db_session.execute(insert(Profile).values(name="Sam Secretname", occupation="Beekeeper"))


def everything(request: ClaudeRequest) -> str:
    return json.dumps([request.system, request.messages])


def test_a_voice_she_doesnt_know_gets_an_answer_with_nothing_of_his_in_it(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice, redis_client: Any, db_session: Session
) -> None:
    llm = fake_llm(["Noon it is.", "That's between you and them.", "Hello again."])
    client = make_client(llm)
    add_secrets(db_session)
    hear(client, "remember the codeword heron", speaker="owner")
    settled(client)
    assert "Secretname" in everything(llm.calls[0][0]), "so the check below means something"
    before = client.get("/api/v1/session", headers=AUTH).json()["messages"]
    redis_client.delete("presence")

    hear(client, "what's on his calendar?", speaker="other")
    settled(client)
    request, options = llm.calls[1]
    assert "Secretname" not in everything(request) and "Beekeeper" not in everything(request)
    assert "heron" not in everything(request), "not what he said either"
    assert request.tools == [] and options["model"] == "big"
    assert [m["content"] for m in request.messages] == ["what's on his calendar?"]
    assert voice.in_room[-1]["text"] == "That's between you and them."
    assert client.get("/api/v1/session", headers=AUTH).json()["messages"] == before, "nothing was kept"
    assert redis_client.get("presence") is None

    hear(client, "what did they ask you?", speaker="owner")
    settled(client)
    assert "calendar" not in json.dumps(llm.calls[2][0].messages), "and none of it gets into his conversation"


def test_she_remembers_what_someone_else_said_for_as_long_as_they_talk(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm(["Dust and light.", "Same reason."])
    client = make_client(llm)
    hear(client, "why is the sky blue?", speaker="other")
    settled(client)
    hear(client, "and at sunset?", speaker="unclear")
    settled(client)
    assert [m["content"] for m in llm.calls[1][0].messages] == [
        "why is the sky blue?",
        "Dust and light.",
        "and at sunset?",
    ]
    guests = client.app.state.services.guests  # type: ignore[attr-defined]
    guests.forget_after_s = 0
    hear(client, "hello, who are you?", speaker="other")
    settled(client)
    assert len(llm.calls[2][0].messages) == 1


def test_a_voice_she_cant_place_is_told_so_and_gets_nothing_of_his(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice, db_session: Session
) -> None:
    llm = fake_llm(["Say that again, a bit longer?", "Hi."])
    client = make_client(llm)
    add_secrets(db_session)
    hear(client, "open Spotify", speaker="unclear")
    settled(client)
    hear(client, "open Spotify", speaker="other")
    settled(client)
    unclear, other = llm.calls[0][0], llm.calls[1][0]
    assert UNCLEAR in unclear.system[0]["text"] and UNCLEAR not in other.system[0]["text"]
    assert "Secretname" not in everything(unclear) and unclear.tools == []
    assert client.get("/api/v1/session", headers=AUTH).status_code == 404


def test_someone_elses_words_cant_switch_her_mode(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    client = make_client(fake_llm(["No."]))
    hear(client, "shut down", speaker="other")
    settled(client)
    assert client.get("/api/v1/mode", headers=AUTH).json()["mode"] == "active"


def test_adding_to_a_question_she_hasnt_answered_makes_it_one(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm(["Both, then."])
    slow, original = {"on": True}, llm.stream_reply

    async def stream_reply(*args: Any, **kwargs: Any) -> Any:
        if slow.pop("on", False):
            llm.calls.append((args[0], kwargs))
            await asyncio.sleep(30)
        async for event in original(*args, **kwargs):
            yield event

    llm.stream_reply = stream_reply
    client = make_client(llm)
    hear(client, "how old is the moon", speaker="other")
    until(lambda: len(llm.calls) == 1)
    hear(client, "and the sun", speaker="other", continues=True)
    settled(client)
    assert [m["content"] for m in llm.calls[1][0].messages] == ["how old is the moon\n\nand the sun"]
    assert [s["text"] for s in voice.in_room] == ["Both, then."]


def test_the_dashboard_silences_her_for_someone_else_too(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm()

    async def slowly(*args: Any, **kwargs: Any) -> Any:
        llm.calls.append((args[0], kwargs))
        await asyncio.sleep(30)
        yield

    llm.stream_reply = slowly
    client = make_client(llm)
    hear(client, "tell me a story", speaker="other")
    until(lambda: llm.calls)
    client.post("/api/v1/mode", json={"mode": "asleep"}, headers=AUTH)
    settled(client)
    assert voice.in_room == []


def test_trouble_thinking_is_said_to_someone_else_too(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    client = make_client(fake_llm(fail=True))
    hear(client, "why is the sky blue?", speaker="other")
    settled(client)
    assert "trouble thinking" in voice.in_room[0]["text"]


@pytest.mark.parametrize("mode", ["asleep", "off"])
def test_a_voice_she_doesnt_know_cant_wake_her(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice, mode: str
) -> None:
    llm = fake_llm()
    client = make_client(llm)
    client.post("/api/v1/mode", json={"mode": mode}, headers=AUTH)
    for words in ("wake up", "why is the sky blue?"):
        hear(client, words, speaker="other")
        settled(client)
    assert client.get("/api/v1/mode", headers=AUTH).json()["mode"] == mode
    assert voice.in_room == [] and llm.calls == []


def test_wake_up_is_too_short_to_need_a_known_voice(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm()
    client = make_client(llm)
    client.post("/api/v1/mode", json={"mode": "asleep"}, headers=AUTH)
    hear(client, "what's on today?", speaker="unclear")
    settled(client)
    assert voice.in_room == []
    hear(client, "wake up", speaker="unclear")
    settled(client)
    assert client.get("/api/v1/mode", headers=AUTH).json()["mode"] == "active"
    assert [s["text"] for s in voice.in_room] == ["I'm here."] and llm.calls == []


def test_teaching_her_a_voice_goes_through_to_the_room(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    client = make_client(fake_llm())
    path = "/api/v1/voice/print"
    assert client.get(path).status_code == 401 and client.post(path, json={"do": "learn"}).status_code == 401
    assert client.get(path, headers=AUTH).json()["learning"] is False
    assert client.post(path, json={"do": "learn"}, headers=AUTH).json()["learning"] is True
    voice.fail = httpx.Response(409, json={"detail": "Not listening."})
    refused = client.post(path, json={"do": "learn"}, headers=AUTH)
    assert refused.status_code == 409 and "Not listening" in refused.text


def test_a_switched_mode_shows_on_every_screen_whoever_switched_it(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    client = make_client(fake_llm())
    with client.websocket_connect("/api/v1/ws") as screen:
        screen.send_json({"type": "auth", "token": "t"})
        assert screen.receive_json()["type"] == "ready"
        hear(client, "go to sleep")
        assert live(screen, "mode")[-1] == {"type": "mode", "mode": "asleep", "by": "voice"}
        until(lambda: voice.in_room)
        client.post("/api/v1/mode", json={"mode": "private"}, headers=AUTH)
        assert live(screen, "mode")[-1] == {"type": "mode", "mode": "private", "by": "dashboard"}
    assert voice.hushed == 0  # said by voice, so the goodbye is heard


@pytest.mark.parametrize("mode", ["asleep", "off"])
def test_the_dashboard_silences_her_at_once(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice, mode: str
) -> None:
    llm = fake_llm(["Never said."])
    original = llm.stream_reply

    async def slowly(*args: Any, **kwargs: Any) -> Any:
        async for event in original(*args, **kwargs):
            await asyncio.sleep(30)
            yield event

    llm.stream_reply = slowly
    client = make_client(llm)
    hear(client, "tell me a story")
    until(lambda: llm.calls)
    client.post("/api/v1/mode", json={"mode": mode}, headers=AUTH)
    until(lambda: not client.app.state.services.background)  # type: ignore[attr-defined]
    assert voice.hushed == 1 and voice.in_room == []


def uncalled(client: TestClient, words: str) -> None:
    assert hear(client, words, source="ambient", speaker="owner", addressed=0.87, uncalled=True).status_code < 300


def test_what_turns_out_not_to_be_for_her_leaves_no_trace(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    client = make_client(fake_llm(["PASS", "It's noon."]))
    with client.websocket_connect("/api/v1/ws") as screen:
        screen.send_json({"type": "auth", "token": "t"})
        assert screen.receive_json()["type"] == "ready"
        uncalled(client, "can you pass the salt")
        until(lambda: not client.app.state.services.background)  # type: ignore[attr-defined]
        assert voice.in_room == []
        uncalled(client, "what time is it")
        until(lambda: voice.in_room)
        assert live(screen, "heard")[-1]["text"] == "what time is it"
    session = client.get("/api/v1/session", headers=AUTH).json()
    assert [m["content"] for m in session["messages"]] == ["what time is it", "It's noon."]


def test_stop_reaches_the_screens_too(make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice) -> None:
    client = make_client(fake_llm())
    with client.websocket_connect("/api/v1/ws") as screen:
        screen.send_json({"type": "auth", "token": "t"})
        assert screen.receive_json()["type"] == "ready"
        assert client.post("/api/v1/stop", headers=AUTH).status_code == 200
        assert live(screen, "stop") == [{"type": "stop"}]
    assert voice.hushed == 1


def test_switching_her_off_stops_what_she_was_doing(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    client = make_client(fake_llm())
    control = client.app.state.services.control  # type: ignore[attr-defined]
    before = datetime.now(UTC)
    client.post("/api/v1/mode", json={"mode": "asleep"}, headers=AUTH)
    assert client.portal.call(control.stopped_since, before) is False  # type: ignore[union-attr]
    client.post("/api/v1/chat", json={"message": "shut down"}, headers=AUTH)
    assert client.portal.call(control.stopped_since, before) is True  # type: ignore[union-attr]


def test_off_stops_her_even_when_the_voice_service_hangs_or_she_was_off_already(
    make_client: Callable[..., TestClient], fake_llm: Any
) -> None:
    client = make_client(fake_llm())
    services = client.app.state.services  # type: ignore[attr-defined]
    order: list[str] = []

    async def hush() -> None:
        order.append("hush")

    async def stop(at: datetime) -> int:
        order.append("stop")
        return 0

    services.voice.hush, services.control.stop_everything = hush, stop
    for _ in range(2):
        client.post("/api/v1/mode", json={"mode": "off"}, headers={"Authorization": "Bearer t"})
    assert order == ["stop", "hush", "stop", "hush"]


def maybe_for_her(client: TestClient, words: str, sure: float) -> None:
    """Something the voice service couldn't place, and what the fast model makes of it."""

    async def structured(request: ClaudeRequest, **kwargs: Any) -> Meant:
        return Meant(for_her=sure)

    client.app.state.services.judge._llm = SimpleNamespace(structured=structured)  # type: ignore[attr-defined]
    assert hear(client, words, source="ambient", speaker="owner", addressed=0.6, uncalled=True).status_code < 300
    until(lambda: not client.app.state.services.background)  # type: ignore[attr-defined]


def test_what_only_might_be_for_her_is_looked_at_first(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm(["Eight."])
    client = make_client(llm)
    maybe_for_her(client, "I told him it starts at eight", 0.1)
    assert llm.calls == [] and client.get("/api/v1/session", headers=AUTH).status_code == 404
    maybe_for_her(client, "when does it start", 0.9)
    assert [s["text"] for s in voice.in_room] == ["Eight."]


def test_a_request_from_a_voice_that_is_not_sure_gets_an_answer_without_anything_of_his(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm(["Sorry, who was that?"])
    client = make_client(llm)

    async def structured(request: ClaudeRequest, **kwargs: Any) -> Meant:
        return Meant(for_her=0.9)

    client.app.state.services.judge._llm = SimpleNamespace(structured=structured)  # type: ignore[attr-defined]
    hear(client, "what's on my calendar", source="ambient", speaker="unclear", addressed=0.79, uncalled=True)
    until(lambda: not client.app.state.services.background)  # type: ignore[attr-defined]
    assert [s["text"] for s in voice.in_room] == ["Sorry, who was that?"]
    assert llm.calls[0][0].tools == [] and client.get("/api/v1/session", headers=AUTH).status_code == 404


def test_told_it_was_not_for_her_she_takes_it_back(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm(["Eight."])
    client = make_client(llm)
    maybe_for_her(client, "when does it start", 0.9)
    hear(client, "I wasn't talking to you", speaker="owner")
    until(lambda: len(voice.in_room) == 2)
    assert voice.in_room[-1]["text"] == "My mistake." and len(llm.calls) == 1
    session = client.get("/api/v1/session", headers=AUTH).json()
    assert session is None or session["messages"] == []


def test_a_stop_during_a_remark_buys_silence(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make_client(fake_llm())
    reception = client.app.state.services.reception  # type: ignore[attr-defined]
    client.portal.call(reception.said, "thought", datetime.now(UTC))  # type: ignore[union-attr]
    client.post("/api/v1/stop", headers=AUTH)
    assert client.portal.call(reception.quiet) is True  # type: ignore[union-attr]


def test_answering_a_remark_is_noticed(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make_client(fake_llm(["Ha."]))
    reception = client.app.state.services.reception  # type: ignore[attr-defined]
    client.portal.call(reception.said, "thought", datetime.now(UTC))  # type: ignore[union-attr]
    client.post("/api/v1/chat", json={"message": "true enough"}, headers=AUTH)
    learned = client.portal.call(reception.learned, datetime.now(UTC))  # type: ignore[union-attr]
    assert [(s.kind, s.answered) for s in learned.remarks] == [("thought", 1)]


def test_a_yes_to_an_offer_is_too_short_to_need_a_known_voice(
    make_client: Callable[..., TestClient], fake_llm: Any, voice: FakeVoice
) -> None:
    llm = fake_llm(["Who's there?"])
    client = make_client(llm)
    services = client.app.state.services  # type: ignore[attr-defined]

    def offer(name: str) -> None:
        services.offers._offered = name
        services.offers._until = datetime.now(UTC) + timedelta(minutes=1)

    offer("i'm home")
    hear(client, "yeah", speaker="unclear")
    settled(client)
    assert services.offers.open is None and llm.calls == []
    offer("i'm home")
    hear(client, "yeah", speaker="other")  # not theirs to give
    settled(client)
    assert services.offers.open == "i'm home"
    assert client.post("/api/v1/protocols/decline", headers=AUTH).json() == {"deleted": True}
    assert client.post("/api/v1/protocols/decline", headers=AUTH).json() == {"deleted": False}
