"""Chat, streaming, sessions, WebSocket and readiness over HTTP, with real Postgres + Redis and a fake LLM."""

import asyncio
import json
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.api.v1 import health
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import AppServices, _NoKeyLLM, assemble_services
from thea_agent.main import create_app
from thea_agent.runtime.loop import FALLBACK_REPLY
from thea_db.models.thea import Config

pytestmark = pytest.mark.integration

TOKEN = "test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def make_client(
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    db_engine: Engine,
    redis_url: str,
    redis_client: Redis,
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


def sse_events(body: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def test_chat_returns_the_reply_and_a_session_id(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make_client(fake_llm(["Hey."]))
    body = client.post("/api/v1/chat", json={"message": "hi"}, headers=AUTH).json()
    assert body["reply"] == "Hey."
    assert isinstance(body["session_id"], int)
    assert body["created_at"].endswith("Z")
    assert body["degraded"] is False


def test_chat_continues_the_given_session(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make_client(fake_llm(["a", "b"]))
    first = client.post("/api/v1/chat", json={"message": "hi"}, headers=AUTH).json()
    second = client.post(
        "/api/v1/chat", json={"message": "again", "session_id": str(first["session_id"])}, headers=AUTH
    ).json()
    assert second["session_id"] == first["session_id"]


def test_llm_failure_is_a_plain_degraded_reply(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    body = make_client(fake_llm(fail=True)).post("/api/v1/chat", json={"message": "hi"}, headers=AUTH).json()
    assert (body["reply"], body["degraded"]) == (FALLBACK_REPLY, True)


def test_chat_stream_sends_session_deltas_and_done(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    response = make_client(fake_llm(["Hey there."])).post("/api/v1/chat/stream", json={"message": "hi"}, headers=AUTH)
    assert response.headers["content-type"].startswith("text/event-stream")
    events = sse_events(response.text)
    kinds = [kind for kind, _ in events]
    assert kinds[0] == "session" and kinds[-1] == "done" and "delta" in kinds
    assert "".join(data["text"] for kind, data in events if kind == "delta").strip() == "Hey there."
    assert events[-1][1]["reply"] == "Hey there."


def test_sessions_list_and_detail(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make_client(fake_llm(["One."]))
    sid = client.post("/api/v1/chat", json={"message": "first"}, headers=AUTH).json()["session_id"]

    listing = client.post("/api/v1/sessions/list", json={"offset": 0, "limit": 10}, headers=AUTH).json()
    assert listing["total"] == 1 and listing["has_more"] is False
    assert listing["items"][0] | {"started_at": None, "last_active_at": None} == {
        "id": sid,
        "channel": "web",
        "started_at": None,
        "last_active_at": None,
        "ended_at": None,
        "message_count": 2,
        "preview": "first",
    }

    detail = client.get(f"/api/v1/session?id={sid}", headers=AUTH).json()
    assert [(m["role"], m["content"]) for m in detail["messages"]] == [("user", "first"), ("assistant", "One.")]


def test_session_without_id_is_the_current_conversation(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    client = make_client(fake_llm(["One."]))
    assert client.get("/api/v1/session", headers=AUTH).status_code == 404
    sid = client.post("/api/v1/chat", json={"message": "first"}, headers=AUTH).json()["session_id"]
    assert client.get("/api/v1/session", headers=AUTH).json()["id"] == sid


def test_unknown_session_is_404(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    assert make_client(fake_llm()).get("/api/v1/session?id=999999", headers=AUTH).status_code == 404


def test_websocket_streams_a_chat_turn(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    with make_client(fake_llm(["Hi."])).websocket_connect("/api/v1/ws") as ws:
        ws.send_json({"type": "auth", "token": TOKEN})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "chat", "message": "hello"})
        kinds = []
        while True:
            event = ws.receive_json()
            kinds.append(event["type"])
            if event["type"] in ("done", "error"):
                break
        assert kinds[0] == "session" and kinds[-1] == "done" and "delta" in kinds

        ws.send_json({"type": "nonsense"})
        assert ws.receive_json()["type"] == "error"  # bad frames are reported, the socket stays open


def test_detailed_health_probes_postgres_and_redis(make_client: Callable[..., TestClient], fake_llm: Any) -> None:
    body = make_client(fake_llm()).get("/health/detailed").json()
    status = {d["name"]: d["ok"] for d in body["dependencies"]}
    assert status == {"postgres": True, "redis": True}


async def test_detailed_health_runs_one_probe_for_concurrent_callers(monkeypatch: pytest.MonkeyPatch) -> None:
    # /health/detailed is unauthenticated: a burst of callers during a DB stall must not stack up threads.
    calls = 0

    def slow_postgres(_services: AppServices) -> None:
        nonlocal calls
        calls += 1
        time.sleep(0.2)

    class Store:
        async def ping(self) -> bool:
            return True

    services = cast(AppServices, SimpleNamespace(store=Store()))
    monkeypatch.setattr(health, "_postgres_ok", slow_postgres)
    prober = health.Prober()
    results = await asyncio.gather(*(prober.check(services) for _ in range(20)))

    assert calls == 1
    assert all(r == results[0] for r in results)
    assert {d.name: d.ok for d in results[0]} == {"postgres": True, "redis": True}


def _open_approval(client: TestClient, redis_url: str, approval_id: str) -> None:
    # Opened the way the executor does, through the same Redis.
    from datetime import UTC, datetime, timedelta

    from thea_db.control_store import ControlStore, PendingApproval

    async def open_it() -> None:
        r = AsyncRedis.from_url(redis_url, decode_responses=True)
        await ControlStore(r).open_approval(
            PendingApproval(
                approval_id, 1, "send_note", "Send 'hi'", {"text": "hi"}, datetime.now(UTC) + timedelta(minutes=2)
            )
        )
        await r.aclose()

    asyncio.run(open_it())


def test_approvals_are_listed_resolved_once_and_need_the_token(
    make_client: Callable[..., TestClient], fake_llm: Any, redis_url: str
) -> None:
    client = make_client(fake_llm())
    _open_approval(client, redis_url, "ap1")

    assert client.get("/api/v1/approvals/pending").status_code == 401
    pending = client.get("/api/v1/approvals/pending", headers=AUTH).json()["items"]
    assert [(p["approval_id"], p["summary"]) for p in pending] == [("ap1", "Send 'hi'")]

    ok = client.post("/api/v1/approvals/resolve", json={"approval_id": "ap1", "approved": False}, headers=AUTH)
    assert ok.json() == {"approval_id": "ap1", "decision": "denied"}
    again = client.post("/api/v1/approvals/resolve", json={"approval_id": "ap1", "approved": True}, headers=AUTH)
    assert again.status_code == 409
    missing = client.post("/api/v1/approvals/resolve", json={"approval_id": "nope", "approved": True}, headers=AUTH)
    assert missing.status_code == 404


def test_stop_cancels_pending_approvals(make_client: Callable[..., TestClient], fake_llm: Any, redis_url: str) -> None:
    client = make_client(fake_llm())
    _open_approval(client, redis_url, "ap2")
    body = client.post("/api/v1/stop", headers=AUTH).json()
    assert body == {"stopped": True, "approvals_cancelled": 1}
    assert client.get("/api/v1/approvals/pending", headers=AUTH).json()["items"] == []
