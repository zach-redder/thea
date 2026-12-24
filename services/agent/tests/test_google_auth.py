"""Google sign-in against a mocked Google: state and PKCE, token storage, refresh, revocation. Synthetic tokens."""

import asyncio
import base64
import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.fernet import Fernet
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert, select
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.integrations.credentials import CredentialVault
from thea_agent.integrations.google_auth import CALENDAR, CALENDAR_SCOPE, GoogleAuth, GoogleAuthError
from thea_db.models.thea import Integrations
from thea_db.oauth_state_store import OAuthStateStore

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)
REDIRECT = "http://localhost:3000/settings/google"


class FakeGoogle:
    """Google's token and revoke endpoints; records every form it was sent."""

    def __init__(self) -> None:
        self.forms: list[tuple[str, dict[str, str]]] = []
        self.token_status = 200
        self.token_body: dict[str, Any] = {
            "access_token": "synthetic-access-1",
            "refresh_token": "synthetic-refresh-1",
            "expires_in": 3600,
            "scope": CALENDAR_SCOPE,
        }

    def handle(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.forms.append((request.url.path, form))
        if request.url.path == "/revoke":
            return httpx.Response(200)
        return httpx.Response(self.token_status, json=self.token_body)


class Clock:
    now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def google() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def vault(db_session: Session, db_session_factory: sessionmaker[Session], clock: Clock) -> CredentialVault:
    db_session.execute(insert(Integrations).values(name=CALENDAR, enabled=True, status="not_configured"))
    return CredentialVault(Fernet.generate_key().decode(), db_session_factory, clock=clock)


@pytest.fixture
async def auth(
    vault: CredentialVault, google: FakeGoogle, clock: Clock, redis_url: str, redis_client: Any
) -> AsyncIterator[GoogleAuth]:
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    http = httpx.AsyncClient(transport=httpx.MockTransport(google.handle))
    yield GoogleAuth("client-id", "client-secret", REDIRECT, vault, OAuthStateStore(redis), http, clock=clock)
    await http.aclose()
    await redis.aclose()


def query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


async def connect(auth: GoogleAuth) -> None:
    await auth.finish(query(await auth.start())["state"], "code-1")


def status(db_session: Session) -> str | None:
    return db_session.execute(select(Integrations.status).where(Integrations.name == CALENDAR)).scalar_one()


async def test_start_asks_for_offline_calendar_access_with_pkce(auth: GoogleAuth) -> None:
    url = await auth.start()
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    q = query(url)
    assert q["scope"] == CALENDAR_SCOPE and q["redirect_uri"] == REDIRECT
    assert (q["access_type"], q["prompt"], q["code_challenge_method"]) == ("offline", "consent", "S256")
    assert "client-secret" not in url


async def test_finish_exchanges_the_code_and_stores_the_tokens(
    auth: GoogleAuth, google: FakeGoogle, vault: CredentialVault, db_session: Session
) -> None:
    q = query(await auth.start())
    await auth.finish(q["state"], "code-1")

    path, form = google.forms[0]
    assert path == "/token" and form["code"] == "code-1" and form["redirect_uri"] == REDIRECT
    challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
    assert challenge == q["code_challenge"]
    stored = await vault.load(CALENDAR)
    assert stored is not None and stored.bundle["refresh_token"] == "synthetic-refresh-1"
    assert stored.expires_at == NOW + timedelta(seconds=3600)
    assert status(db_session) == "connected"


async def test_a_state_works_once_and_a_made_up_one_never_does(auth: GoogleAuth, google: FakeGoogle) -> None:
    state = query(await auth.start())["state"]
    await auth.finish(state, "code-1")
    for bad in (state, "made-up"):
        with pytest.raises(GoogleAuthError, match="expired"):
            await auth.finish(bad, "code-2")
    assert len(google.forms) == 1  # Google is never asked to honour a sign-in we didn't start


async def test_unticking_the_calendar_permission_does_not_count_as_connected(
    auth: GoogleAuth, google: FakeGoogle, db_session: Session
) -> None:
    google.token_body["scope"] = "openid"
    with pytest.raises(GoogleAuthError, match="calendar permission"):
        await connect(auth)
    assert status(db_session) == "not_configured"


async def test_a_fresh_token_is_reused_and_an_old_one_refreshed_once(
    auth: GoogleAuth, google: FakeGoogle, clock: Clock, vault: CredentialVault
) -> None:
    await connect(auth)
    assert await auth.access_token(CALENDAR) == "synthetic-access-1"
    assert len(google.forms) == 1

    clock.now = NOW + timedelta(minutes=59, seconds=30)
    google.token_body = {"access_token": "synthetic-access-2", "expires_in": 3600, "scope": CALENDAR_SCOPE}
    tokens = await asyncio.gather(auth.access_token(CALENDAR), auth.access_token(CALENDAR))
    assert list(tokens) == ["synthetic-access-2"] * 2
    assert [f["grant_type"] for _, f in google.forms] == ["authorization_code", "refresh_token"]
    stored = await vault.load(CALENDAR)
    assert stored is not None and stored.bundle["refresh_token"] == "synthetic-refresh-1"  # Google doesn't resend it


async def test_a_dead_refresh_token_asks_for_a_reconnect(
    auth: GoogleAuth, google: FakeGoogle, clock: Clock, vault: CredentialVault, db_session: Session
) -> None:
    await connect(auth)
    clock.now = NOW + timedelta(hours=2)
    google.token_status, google.token_body = 400, {"error": "invalid_grant"}
    with pytest.raises(GoogleAuthError, match="reconnect"):
        await auth.access_token(CALENDAR)
    assert await vault.load(CALENDAR) is None
    assert status(db_session) == "expired"


async def test_a_google_outage_keeps_the_connection(
    auth: GoogleAuth, google: FakeGoogle, clock: Clock, vault: CredentialVault
) -> None:
    await connect(auth)
    clock.now = NOW + timedelta(hours=2)
    google.token_status, google.token_body = 503, {}
    with pytest.raises(GoogleAuthError, match="didn't answer"):
        await auth.access_token(CALENDAR)
    assert await vault.load(CALENDAR) is not None


async def test_disconnect_revokes_and_forgets(
    auth: GoogleAuth, google: FakeGoogle, vault: CredentialVault, db_session: Session
) -> None:
    await connect(auth)
    await auth.disconnect(CALENDAR)
    assert google.forms[-1] == ("/revoke", {"token": "synthetic-refresh-1"})
    assert await vault.load(CALENDAR) is None and status(db_session) == "not_configured"
    with pytest.raises(GoogleAuthError, match="isn't connected"):
        await auth.access_token(CALENDAR)


async def test_start_says_what_is_missing(vault: CredentialVault, redis_url: str) -> None:
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    auth = GoogleAuth(None, None, REDIRECT, vault, OAuthStateStore(redis), httpx.AsyncClient(), clock=lambda: NOW)
    assert not auth.configured
    with pytest.raises(GoogleAuthError, match="GOOGLE_CLIENT_ID"):
        await auth.start()
    await redis.aclose()
