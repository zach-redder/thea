"""Project tiles: whatever the last sync saw, and nothing from a platform that's off."""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.integrations.platforms import PlatformSync, Project
from thea_agent.main import create_app
from thea_db.awareness_store import AwarenessStore
from thea_db.models.thea import Tools

pytestmark = pytest.mark.integration


class FakePlatform:
    name, label, configured = "vercel", "Vercel", True
    asked = 0

    async def report(self, now: datetime) -> str:
        return ""

    async def projects(self) -> list[Project]:
        self.asked += 1
        return [Project("site", "failed", "problem", "Vercel: site failed"), Project("shop", "live", "ok")]


@pytest.fixture
async def awareness(redis_url: str, redis_client: Any) -> AsyncIterator[AwarenessStore]:
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    yield AwarenessStore(redis)
    await redis.aclose()


@pytest.fixture
def client(
    db_session_factory: sessionmaker[Session], db_engine: Engine, redis_url: str, redis_client: Any
) -> Iterator[TestClient]:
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


async def test_tiles_come_from_the_last_sync_and_go_when_switched_off(
    client: TestClient, awareness: AwarenessStore, db_session: Session, db_session_factory: sessionmaker[Session]
) -> None:
    assert client.get("/api/v1/projects").json() == {"items": []}
    db_session.execute(insert(Tools).values(name="vercel_status", enabled=True))
    platform = FakePlatform()
    sync = PlatformSync(platform, awareness, db_session_factory)
    await sync.run(datetime(2026, 12, 24, 20, tzinfo=UTC))
    assert platform.asked == 1  # one look feeds both the tiles and the news
    [news] = await awareness.current()
    assert news.lines == ["Vercel: site failed"]
    site, shop = client.get("/api/v1/projects").json()["items"]
    assert site == {
        "platform": "Vercel",
        "name": "site",
        "state": "failed",
        "health": "problem",
        "checked_at": "2026-12-24T20:00:00Z",
    }
    assert shop["health"] == "ok"

    db_session.execute(update(Tools).values(enabled=False))
    await sync.run(datetime(2026, 12, 24, 21, tzinfo=UTC))
    assert client.get("/api/v1/projects").json() == {"items": []}
