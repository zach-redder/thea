"""Connected accounts over HTTP: status list, connect/finish/disconnect. Google is mocked."""

import json
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.integrations.keys import ConnectorKeys
from thea_agent.integrations.oauth import AppKeys
from thea_agent.main import create_app
from thea_db.models.thea import Integrations, Tools

pytestmark = pytest.mark.integration

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
FINISH = {"provider": "google", "code": "c"}
AUTH = {"Authorization": "Bearer test-token"}


bank_states: list[str] = []
BANK = {
    "/link/token/create": {"link_token": "l", "hosted_link_url": "https://secure.plaid.com/hl/1"},
    "/link/token/get": {"link_sessions": [{"results": {"item_add_results": [{"public_token": "p"}]}}]},
    "/item/public_token/exchange": {"access_token": "synthetic-bank"},
    "/item/remove": {},
}


def google(request: httpx.Request) -> httpx.Response:
    if request.url.host == "production.plaid.com":
        if request.url.path == "/link/token/create":
            back = json.loads(request.content)["hosted_link"]["completion_redirect_uri"]
            bank_states[:] = parse_qs(urlsplit(back).query)["state"]
        return httpx.Response(200, json=BANK[request.url.path])
    if request.url.path == "/token":
        return httpx.Response(
            200,
            json={
                "access_token": "synthetic-access",
                "refresh_token": "synthetic-refresh",
                "expires_in": 3600,
                "scope": CALENDAR_SCOPE,
            },
        )
    return httpx.Response(200, json={})


@pytest.fixture
def make(
    db_session: Session, db_session_factory: sessionmaker[Session], db_engine: Engine, redis_url: str, redis_client: Any
) -> Iterator[Callable[..., TestClient]]:
    iid = db_session.execute(
        insert(Integrations)
        .values(name="google_calendar", enabled=True, status="not_configured")
        .returning(Integrations.id)
    ).scalar_one()
    db_session.execute(insert(Integrations).values(name="plaid", enabled=True, status="not_configured"))
    db_session.execute(insert(Integrations).values(name="spotify", enabled=False, status="not_configured"))
    db_session.execute(insert(Tools).values(name="calendar_manage", enabled=True, integration_id=iid))
    opened: list[TestClient] = []

    def build(client_id: str | None = "client-id") -> TestClient:
        services = assemble_services(
            engine=db_engine,
            session_factory=db_session_factory,
            redis=AsyncRedis.from_url(redis_url, decode_responses=True),
            llm=_NoKeyLLM(),
            extraction_llm=_NoKeyLLM(),
            embedder=None,
            http=httpx.AsyncClient(transport=httpx.MockTransport(google)),
            keys=ConnectorKeys(plaid_client_id="id", plaid_secret="secret"),
            credential_key=Fernet.generate_key().decode(),
            oauth_apps={"google": AppKeys(client_id, "client-secret")} if client_id else {},
        )
        settings = Settings(thea_api_token=SecretStr("test-token"), environment="test")
        app = create_app(settings, services=services)
        app.dependency_overrides[get_settings] = lambda: settings
        client = TestClient(app)
        client.__enter__()
        opened.append(client)
        return client

    yield build
    for client in opened:
        client.__exit__(None, None, None)


def listed(client: TestClient) -> dict[str, dict[str, Any]]:
    items = client.get("/api/v1/integrations", headers=AUTH).json()["items"]
    return {i["name"]: i for i in items}


def test_connect_finish_and_disconnect(make: Callable[..., TestClient]) -> None:
    client = make()
    before = listed(client)
    assert before["google_calendar"] == {
        "name": "google_calendar",
        "enabled": True,
        "status": "not_configured",
        "can_connect": True,
    }
    assert before["spotify"]["can_connect"] is False

    url = client.post("/api/v1/integrations/connect", json={"name": "google_calendar"}, headers=AUTH).json()[
        "authorize_url"
    ]
    state = parse_qs(urlsplit(url).query)["state"][0]
    done = client.post("/api/v1/integrations/finish", json={**FINISH, "state": state}, headers=AUTH)
    assert done.status_code == 200 and "synthetic" not in done.text
    assert listed(client)["google_calendar"]["status"] == "connected"

    replay = client.post("/api/v1/integrations/finish", json={**FINISH, "state": state}, headers=AUTH)
    assert replay.status_code == 400 and "expired" in replay.json()["detail"]

    gone = client.post("/api/v1/integrations/disconnect", json={"name": "google_calendar"}, headers=AUTH)
    assert gone.json() == {"disconnected": True, "revocation": "revoked"}
    assert listed(client)["google_calendar"]["status"] == "not_configured"


def test_connecting_without_app_credentials_says_what_is_missing(make: Callable[..., TestClient]) -> None:
    client = make(client_id=None)
    assert listed(client)["google_calendar"]["can_connect"] is False
    response = client.post("/api/v1/integrations/connect", json={"name": "google_calendar"}, headers=AUTH)
    assert response.status_code == 409 and "GOOGLE_CLIENT_ID" in response.json()["detail"]


@pytest.mark.parametrize("action", ["connect", "finish", "disconnect"])
def test_every_step_needs_the_token(make: Callable[..., TestClient], action: str) -> None:
    body = {**FINISH, "name": "google_calendar", "state": "s"}
    assert make().post(f"/api/v1/integrations/{action}", json=body).status_code == 401


@pytest.mark.parametrize("name", ["github", "spotify", "made_up"])
def test_only_enabled_accounts_with_a_sign_in_can_be_connected(make: Callable[..., TestClient], name: str) -> None:
    response = make().post("/api/v1/integrations/connect", json={"name": name}, headers=AUTH)
    assert response.status_code == 409  # github uses a key; spotify is switched off


def test_a_bank_connects_through_the_same_routes(make: Callable[..., TestClient]) -> None:
    client = make()
    assert listed(client)["plaid"]["can_connect"] is True
    url = client.post("/api/v1/integrations/connect", json={"name": "plaid"}, headers=AUTH).json()["authorize_url"]
    assert url == "https://secure.plaid.com/hl/1"
    [state] = bank_states
    done = client.post("/api/v1/integrations/finish", json={"provider": "plaid", "state": state}, headers=AUTH)
    assert done.json()["name"] == "plaid" and listed(client)["plaid"]["status"] == "connected"
    gone = client.post("/api/v1/integrations/disconnect", json={"name": "plaid"}, headers=AUTH)
    assert gone.json()["revocation"] == "revoked" and listed(client)["plaid"]["status"] == "not_configured"


def test_other_sign_ins_need_their_code(make: Callable[..., TestClient]) -> None:
    body = {"provider": "google", "state": "s"}
    assert make().post("/api/v1/integrations/finish", json=body, headers=AUTH).status_code == 400
