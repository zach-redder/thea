"""Memory API: browse, search, forget, delete, and ending a conversation on request."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import assemble_services
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.main import create_app
from thea_agent.memory.operations import Extraction, ExtractionOutput, MemoryOp
from thea_db.db import transaction
from thea_db.models.identity import Relationships
from thea_db.models.thea import Config
from thea_db.repositories import conversation_repo, memory_repo

pytestmark = pytest.mark.integration

TOKEN = "test-token-memory"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
T0 = datetime(2026, 12, 20, 18, 0, tzinfo=UTC)


class FakeStructured:
    def __init__(self, result: Extraction | Exception) -> None:
        self.result = result

    async def structured(self, request: Any, **kwargs: Any) -> Any:
        if isinstance(self.result, Exception):
            raise self.result
        return ExtractionOutput.from_extraction(self.result)


@pytest.fixture
def make_client(
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    db_engine: Engine,
    redis_url: str,
    redis_client: Redis,
    fake_llm: Any,
) -> Iterator[Callable[..., TestClient]]:
    db_session.execute(insert(Config).values(name="THEA", default_model="model-big", fast_model="model-small"))
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    stack = ExitStack()

    def build(extraction: Extraction | Exception | None = None) -> TestClient:
        services = assemble_services(
            engine=db_engine,
            session_factory=db_session_factory,
            redis=redis,
            llm=fake_llm(["ok"]),
            extraction_llm=FakeStructured(extraction or Extraction(summary="Nothing much.")),
            embedder=None,
        )
        settings = Settings(thea_api_token=SecretStr(TOKEN), environment="test")
        app = create_app(settings, services=services)
        app.dependency_overrides[get_settings] = lambda: settings
        return stack.enter_context(TestClient(app))

    with stack:
        yield build


def seed(factory: sessionmaker[Session], content: str, **kw: Any) -> int:
    with transaction(factory) as session:
        return memory_repo.insert_memory(
            session,
            content=content,
            occurred_at=kw.pop("occurred_at", T0),
            source=kw.pop("source", "conversation:7"),
            salience=kw.pop("salience", 3),
            created_at=kw.pop("created_at", T0),
            **kw,
        ).id


def test_list_returns_provenance_and_entity_names(
    make_client: Callable[..., TestClient], db_session_factory: sessionmaker[Session], db_session: Session
) -> None:
    maya = db_session.execute(insert(Relationships).values(name="Maya").returning(Relationships.id)).scalar_one()
    linked = seed(db_session_factory, "Flies in Friday.", related_table="identity.relationships", related_id=maya)
    seed(db_session_factory, "Likes oat milk.", created_at=T0 - timedelta(days=1))

    body = make_client().post("/api/v1/memories/list", json={}, headers=AUTH).json()

    assert (body["total"], body["has_more"]) == (2, False)
    first = body["items"][0]
    assert first["id"] == linked
    assert (first["conversation_id"], first["related_name"], first["status"]) == (7, "Maya", "active")


def test_list_filters_by_search_and_status(
    make_client: Callable[..., TestClient], db_session_factory: sessionmaker[Session]
) -> None:
    keep = seed(db_session_factory, "Likes oat milk.")
    gone = seed(db_session_factory, "Hates cilantro.")
    client = make_client()
    client.post(f"/api/v1/memories/forget?id={gone}", headers=AUTH)

    found = client.post("/api/v1/memories/list", json={"search": "oat"}, headers=AUTH).json()
    assert [m["id"] for m in found["items"]] == [keep]
    forgotten = client.post("/api/v1/memories/list", json={"status": "forgotten"}, headers=AUTH).json()
    assert [m["id"] for m in forgotten["items"]] == [gone]
    assert client.post("/api/v1/memories/list", json={"status": "bogus"}, headers=AUTH).status_code == 422


def test_forget_and_delete(make_client: Callable[..., TestClient], db_session_factory: sessionmaker[Session]) -> None:
    one, two = seed(db_session_factory, "One."), seed(db_session_factory, "Two.")
    client = make_client()

    forgotten = client.post(f"/api/v1/memories/forget?id={one}", headers=AUTH)
    assert (forgotten.status_code, forgotten.json()["status"]) == (200, "forgotten")
    assert client.post(f"/api/v1/memories/delete?id={two}", headers=AUTH).json() == {"deleted": True}
    with transaction(db_session_factory) as session:
        assert memory_repo.get_memory(session, two) is None
    assert client.post("/api/v1/memories/forget?id=999999", headers=AUTH).status_code == 404
    assert client.post("/api/v1/memories/delete?id=999999", headers=AUTH).status_code == 404


def test_end_session_extracts_and_closes(
    make_client: Callable[..., TestClient], db_session_factory: sessionmaker[Session]
) -> None:
    with transaction(db_session_factory) as session:
        convo = conversation_repo.create_conversation(session, channel="web", started_at=T0)
        conversation_repo.append_message(
            session, convo.id, role="user", content="Launch is Friday.", channel="web", created_at=T0
        )
    extraction = Extraction(summary="Launch date.", operations=[MemoryOp(op="remember", content="Launch is Friday.")])

    body = make_client(extraction).post("/api/v1/sessions/end", json={"session_id": convo.id}, headers=AUTH).json()

    assert body == {"session_id": convo.id, "ended": True, "summary": "Launch date.", "remembered": 1}


def test_end_session_errors(make_client: Callable[..., TestClient], db_session_factory: sessionmaker[Session]) -> None:
    assert make_client().post("/api/v1/sessions/end", json={}, headers=AUTH).status_code == 404  # no current one
    with transaction(db_session_factory) as session:
        convo = conversation_repo.create_conversation(session, channel="web", started_at=T0)
        conversation_repo.append_message(session, convo.id, role="user", content="hi", channel="web", created_at=T0)
    down = make_client(LLMUnavailable("down")).post("/api/v1/sessions/end", json={"session_id": convo.id}, headers=AUTH)
    assert down.status_code == 503


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/v1/memories/list", {}),
        ("/api/v1/memories/forget?id=1", None),
        ("/api/v1/memories/delete?id=1", None),
        ("/api/v1/sessions/end", {}),
    ],
)
def test_memory_routes_require_auth(make_client: Callable[..., TestClient], path: str, body: Any) -> None:
    assert make_client().post(path, json=body).status_code == 401
