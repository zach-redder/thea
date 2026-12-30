"""Web Push: which devices get told, what happens to dead ones, and when an approval buzzes the phone."""

import asyncio
import base64
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.push import Device, Gone, Note, Notifier, PushFailed, VapidKeys, notify_tools
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.main import create_app
from thea_agent.tools.registry import ToolContext, ToolFailure
from thea_db.control_store import ControlStore, PendingApproval

pytestmark = pytest.mark.integration


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


P256DH, SECRET = b64(b"\x04" + b"k" * 64), b64(b"s" * 16)
PHONE = "https://web.push.apple.com/abc"
LAPTOP = "https://fcm.googleapis.com/fcm/send/xyz"
KEYS = VapidKeys(public="public-key", private="private-key", subject="https://thea.example")


class FakePush:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any], int]] = []
        self.fails: dict[str, Exception] = {}

    async def __call__(self, device: Device, data: str, keys: VapidKeys, ttl: int) -> None:
        if device.endpoint in self.fails:
            raise self.fails[device.endpoint]
        self.sent.append((device.endpoint, json.loads(data), ttl))


@pytest.fixture
def push() -> FakePush:
    return FakePush()


@pytest.fixture
def client(
    db_session_factory: sessionmaker[Session], db_engine: Engine, redis_url: str, redis_client: Any, push: FakePush
) -> Iterator[TestClient]:
    services = assemble_services(
        engine=db_engine,
        session_factory=db_session_factory,
        redis=AsyncRedis.from_url(redis_url, decode_responses=True),
        llm=_NoKeyLLM(),
        extraction_llm=_NoKeyLLM(),
        embedder=None,
        vapid=KEYS,
        push_send=push,
    )
    settings = Settings(thea_api_token=SecretStr("test-token"), environment="test")
    app = create_app(settings, services=services)
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as c:
        yield c


def subscribe(client: TestClient, endpoint: str = PHONE, **changes: Any) -> int:
    body = {"endpoint": endpoint, "keys": {"p256dh": P256DH, "auth": SECRET}, "device": "iPhone", **changes}
    return client.post("/api/v1/push/subscribe", json=body).status_code


def test_subscribing_twice_is_one_device_and_unsubscribing_stops_it(client: TestClient, push: FakePush) -> None:
    assert client.get("/api/v1/push/key").json() == {"public_key": "public-key"}
    assert [subscribe(client), subscribe(client), subscribe(client, LAPTOP)] == [200, 200, 200]
    assert client.post("/api/v1/push/test").json() == {"sent": 2}
    assert sorted(e for e, _, _ in push.sent) == [LAPTOP, PHONE]
    client.post("/api/v1/push/unsubscribe", json={"endpoint": LAPTOP})
    assert client.post("/api/v1/push/test").json() == {"sent": 1}


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://web.push.apple.com/abc",
        "https://192.168.1.1/admin",
        "https://localhost:8030/api/v1/commands",
        "https://web.push.apple.com.evil.example/abc",
        "https://web.push.apple.com@evil.example/abc",
        "https://web.push.apple.com:8443/abc",
        "https://web.push.apple.com:port/abc",
        "https://[broken/abc",
    ],
)
def test_only_the_browser_vendors_push_services_are_ever_called(client: TestClient, endpoint: str) -> None:
    assert subscribe(client, endpoint) == 422


def test_keys_that_could_never_encrypt_are_refused(client: TestClient) -> None:
    assert subscribe(client, keys={"p256dh": "short", "auth": SECRET}) == 422
    assert subscribe(client, keys={"p256dh": P256DH, "auth": "!"}) == 422


def test_a_dead_device_is_dropped_and_a_failing_one_kept(client: TestClient, push: FakePush) -> None:
    subscribe(client)
    subscribe(client, LAPTOP)
    push.fails = {PHONE: Gone(), LAPTOP: PushFailed("503")}
    assert client.post("/api/v1/push/test").json() == {"sent": 0}
    push.fails = {}
    assert client.post("/api/v1/push/test").json() == {"sent": 1}
    assert push.sent[0][0] == LAPTOP


async def test_without_keys_nothing_is_sent(db_session_factory: sessionmaker[Session], push: FakePush) -> None:
    notifier = Notifier(db_session_factory, None, send=push)
    assert notifier.public_key is None
    assert await notifier.notify(Note("THEA", "hi"), ttl_s=60) == 0


async def test_an_approval_buzzes_only_if_still_waiting(
    db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any, push: FakePush
) -> None:
    notifier = Notifier(db_session_factory, KEYS, send=push)
    await notifier.subscribe(Device(PHONE, P256DH, SECRET, "iPhone"), at=datetime.now(UTC))
    control = ControlStore(AsyncRedis.from_url(redis_url, decode_responses=True))

    async def ask(approval_id: str) -> PendingApproval:
        approval = PendingApproval(
            id=approval_id,
            session_id=1,
            tool="send_email",
            summary="Email Sam: " + "x" * 400,
            arguments={"body": "private"},
            expires_at=datetime.now(UTC) + timedelta(seconds=100),
        )
        await control.open_approval(approval)
        return approval

    quick = await ask("quick")
    nudge = asyncio.create_task(notifier.nudge(quick, control, after_s=0.05))
    await control.decide("quick", "approved")
    await nudge
    assert push.sent == []

    await notifier.nudge(await ask("slow"), control, after_s=0)
    [(endpoint, note, ttl)] = push.sent
    assert endpoint == PHONE and 90 <= ttl <= 100  # no use arriving after it expired
    assert note["title"] == "THEA needs your OK" and note["body"].startswith("Email Sam")
    assert len(note["body"]) <= 160 and "private" not in json.dumps(note)
    assert note["url"] == "/" and note["tag"] == "approval-slow"


async def test_a_device_that_missed_it_is_tried_again_while_the_others_have_it(
    db_session_factory: sessionmaker[Session], push: FakePush
) -> None:
    notifier = Notifier(db_session_factory, KEYS, send=push)
    notifier.again_after_s = (0.01, 0.01)
    for endpoint in (PHONE, LAPTOP):
        await notifier.subscribe(Device(endpoint, P256DH, SECRET, endpoint[-3:]), at=datetime.now(UTC))
    push.fails[PHONE] = PushFailed("no network yet")
    reached = await notifier.send(Note("THEA", "hi"), ttl_s=60)
    assert (reached.devices, reached.missed, reached.count) == (["xyz"], ["abc"], 1)
    push.fails.clear()
    await asyncio.sleep(0.1)
    assert [s[0] for s in push.sent] == [LAPTOP, PHONE]


async def test_she_can_send_one_and_says_where_it_went(
    db_session_factory: sessionmaker[Session], push: FakePush
) -> None:
    async def on_the_pc(title: str, body: str, tag: str) -> bool:
        return True

    notifier = Notifier(db_session_factory, KEYS, send=push, desktop=on_the_pc)
    await notifier.subscribe(Device(PHONE, P256DH, SECRET, "iPhone"), at=datetime.now(UTC))
    [tool] = notify_tools(notifier)
    ctx = ToolContext(session_id=1, now=datetime.now(UTC), timezone="UTC", location=None)
    assert await tool.handler({"text": "The oven is on"}, ctx) == "Sent to the PC and iPhone."
    assert push.sent[0][1]["body"] == "The oven is on"
    push.fails[PHONE] = PushFailed("x")
    said = await tool.handler({"text": "again"}, ctx)
    assert "Sent to the PC" in said and "iPhone didn't take it" in said


async def test_a_notification_that_reached_nothing_is_not_called_sent(
    db_session_factory: sessionmaker[Session], push: FakePush
) -> None:
    [tool] = notify_tools(Notifier(db_session_factory, KEYS, send=push))
    ctx = ToolContext(session_id=1, now=datetime.now(UTC), timezone="UTC", location=None)
    with pytest.raises(ToolFailure):
        await tool.handler({"text": "x"}, ctx)
