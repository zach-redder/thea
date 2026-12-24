import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.websockets import WebSocketDisconnect

from thea_agent.core.config import Settings, get_settings
from thea_agent.main import create_app

TOKEN = "test-token"


def make_client(token: str | None) -> TestClient:
    settings = Settings(thea_api_token=SecretStr(token) if token else None, environment="test")
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_health_is_public() -> None:
    response = make_client(TOKEN).get("/health")

    assert response.status_code == 200
    assert response.json()["service"] == "thea-agent"


def test_api_rejects_a_missing_token() -> None:
    assert make_client(TOKEN).post("/api/v1/chat", json={"message": "hi"}).status_code == 401


def test_api_fails_closed_when_no_token_is_configured() -> None:
    assert make_client(None).post("/api/v1/chat", json={"message": "hi"}).status_code == 503


def test_unbuilt_endpoints_report_501() -> None:
    response = make_client(TOKEN).post("/api/v1/memories/list", json={}, headers={"Authorization": f"Bearer {TOKEN}"})

    assert response.status_code == 501


def test_chat_before_startup_is_503_not_a_crash() -> None:
    # make_client doesn't run the lifespan, so the runtime isn't built.
    response = make_client(TOKEN).post(
        "/api/v1/chat", json={"message": "hi"}, headers={"Authorization": f"Bearer {TOKEN}"}
    )

    assert response.status_code == 503


def test_websocket_closes_on_a_bad_token() -> None:
    with make_client(TOKEN).websocket_connect("/api/v1/ws") as ws:
        ws.send_json({"type": "auth", "token": "wrong"})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()

    assert closed.value.code == 1008


def test_websocket_accepts_a_good_token() -> None:
    with make_client(TOKEN).websocket_connect("/api/v1/ws") as ws:
        ws.send_json({"type": "auth", "token": TOKEN})

        assert ws.receive_json()["type"] == "error"  # authenticated; runtime not started in this client


PLANNED_ROUTES = [
    ("GET", "/api/v1/today", None),
    ("GET", "/api/v1/stats/summary", None),
    ("GET", "/api/v1/stats/series?area=sleep", None),
    ("POST", "/api/v1/habits/list", {}),
    ("POST", "/api/v1/habits/log", {"habit_id": 1}),
    ("POST", "/api/v1/life/list", {}),
    ("POST", "/api/v1/phone/context", {"place": "home", "movement": "arriving"}),
    ("POST", "/api/v1/phone/share", {"kind": "link", "content": "https://example.com"}),
    ("POST", "/api/v1/stop", None),
]


@pytest.mark.parametrize(("method", "path", "body"), PLANNED_ROUTES)
def test_planned_routes_require_auth(method: str, path: str, body: dict[str, object] | None) -> None:
    response = make_client(TOKEN).request(method, path, json=body)

    assert response.status_code == 401


@pytest.mark.parametrize(("method", "path", "body"), PLANNED_ROUTES)
def test_planned_routes_exist_but_are_not_built(method: str, path: str, body: dict[str, object] | None) -> None:
    response = make_client(TOKEN).request(method, path, json=body, headers={"Authorization": f"Bearer {TOKEN}"})

    assert response.status_code in (501, 202)
