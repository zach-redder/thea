"""Signing in to accounts against mocked providers: state and PKCE, storage, refresh, revocation. Synthetic tokens."""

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
from thea_agent.integrations.oauth import CALENDAR, AppKeys, OAuthAccounts, SignInError
from thea_db.models.thea import Integrations
from thea_db.oauth_state_store import OAuthStateStore

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)
REDIRECT = "http://localhost:3000/settings/google"
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
KEYS = {n: AppKeys(f"{n}-client-id", f"{n}-client-secret") for n in ("google", "microsoft", "spotify", "twitch")}
WEB = "http://localhost:3000/"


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
    for name in (CALENDAR, "gmail", "outlook", "spotify", "twitch"):
        db_session.execute(insert(Integrations).values(name=name, enabled=True, status="not_configured"))
    return CredentialVault(Fernet.generate_key().decode(), db_session_factory, clock=clock)


@pytest.fixture
async def auth(
    vault: CredentialVault, google: FakeGoogle, clock: Clock, redis_url: str, redis_client: Any
) -> AsyncIterator[OAuthAccounts]:
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    http = httpx.AsyncClient(transport=httpx.MockTransport(google.handle))
    yield OAuthAccounts(KEYS, WEB, vault, OAuthStateStore(redis), http, clock=clock)
    await http.aclose()
    await redis.aclose()


def query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


async def connect(auth: OAuthAccounts) -> None:
    await auth.finish("google", query(await auth.start(CALENDAR))["state"], "code-1")


def status(db_session: Session) -> str | None:
    return db_session.execute(select(Integrations.status).where(Integrations.name == CALENDAR)).scalar_one()


async def test_start_asks_for_offline_calendar_access_with_pkce(auth: OAuthAccounts) -> None:
    url = await auth.start(CALENDAR)
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    q = query(url)
    assert q["scope"] == CALENDAR_SCOPE and q["redirect_uri"] == REDIRECT
    assert (q["access_type"], q["prompt"], q["code_challenge_method"]) == ("offline", "consent", "S256")
    assert "client-secret" not in url and q["client_id"] == "google-client-id"


async def test_finish_exchanges_the_code_and_stores_the_tokens(
    auth: OAuthAccounts, google: FakeGoogle, vault: CredentialVault, db_session: Session
) -> None:
    q = query(await auth.start(CALENDAR))
    await auth.finish("google", q["state"], "code-1")

    path, form = google.forms[0]
    assert path == "/token" and form["code"] == "code-1" and form["redirect_uri"] == REDIRECT
    challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
    assert challenge == q["code_challenge"]
    stored = await vault.load(CALENDAR)
    assert stored is not None and stored.bundle["refresh_token"] == "synthetic-refresh-1"
    assert stored.expires_at == NOW + timedelta(seconds=3600)
    assert status(db_session) == "connected"


async def test_a_state_works_once_and_a_made_up_one_never_does(auth: OAuthAccounts, google: FakeGoogle) -> None:
    state = query(await auth.start(CALENDAR))["state"]
    await auth.finish("google", state, "code-1")
    for bad in (state, "made-up"):
        with pytest.raises(SignInError, match="expired"):
            await auth.finish("google", bad, "code-2")
    assert len(google.forms) == 1  # Google is never asked to honour a sign-in we didn't start


async def test_unticking_the_calendar_permission_does_not_count_as_connected(
    auth: OAuthAccounts, google: FakeGoogle, db_session: Session
) -> None:
    google.token_body["scope"] = "openid"
    with pytest.raises(SignInError, match="calendar permission"):
        await connect(auth)
    assert status(db_session) == "not_configured"


async def test_a_fresh_token_is_reused_and_an_old_one_refreshed_once(
    auth: OAuthAccounts, google: FakeGoogle, clock: Clock, vault: CredentialVault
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
    auth: OAuthAccounts, google: FakeGoogle, clock: Clock, vault: CredentialVault, db_session: Session
) -> None:
    await connect(auth)
    clock.now = NOW + timedelta(hours=2)
    google.token_status, google.token_body = 400, {"error": "invalid_grant"}
    with pytest.raises(SignInError, match="reconnect"):
        await auth.access_token(CALENDAR)
    assert await vault.load(CALENDAR) is None
    assert status(db_session) == "expired"


async def test_a_google_outage_keeps_the_connection(
    auth: OAuthAccounts, google: FakeGoogle, clock: Clock, vault: CredentialVault
) -> None:
    await connect(auth)
    clock.now = NOW + timedelta(hours=2)
    google.token_status, google.token_body = 503, {}
    with pytest.raises(SignInError, match="didn't answer"):
        await auth.access_token(CALENDAR)
    assert await vault.load(CALENDAR) is not None


async def test_disconnect_revokes_and_forgets(
    auth: OAuthAccounts, google: FakeGoogle, vault: CredentialVault, db_session: Session
) -> None:
    await connect(auth)
    assert await auth.disconnect(CALENDAR) == "revoked"
    assert google.forms[-1] == ("/revoke", {"token": "synthetic-refresh-1"})
    assert await vault.load(CALENDAR) is None and status(db_session) == "not_configured"
    with pytest.raises(SignInError, match="isn't connected"):
        await auth.access_token(CALENDAR)


async def test_start_says_what_is_missing(vault: CredentialVault, redis_url: str) -> None:
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    auth = OAuthAccounts({}, WEB, vault, OAuthStateStore(redis), httpx.AsyncClient(), clock=lambda: NOW)
    assert not auth.configured(CALENDAR)
    with pytest.raises(SignInError, match="GOOGLE_CLIENT_ID"):
        await auth.start(CALENDAR)
    await redis.aclose()


async def test_each_google_product_asks_only_for_its_own_permissions(auth: OAuthAccounts) -> None:
    scope = query(await auth.start("gmail"))["scope"]
    assert "gmail.readonly" in scope and "calendar" not in scope


async def test_disconnecting_one_google_product_does_not_revoke_the_others(
    auth: OAuthAccounts, google: FakeGoogle, vault: CredentialVault
) -> None:
    """Google revokes every permission THEA has at once, so it's only asked to when nothing else is connected."""
    await connect(auth)
    q = query(await auth.start("gmail"))
    google.token_body = {**google.token_body, "refresh_token": "synthetic-refresh-2", "scope": q["scope"]}
    assert await auth.finish("google", q["state"], "code-2") == "gmail"

    assert await auth.disconnect(CALENDAR) == "kept"
    assert await vault.load(CALENDAR) is None and await vault.load("gmail") is not None
    assert await auth.disconnect("gmail") == "revoked"
    assert [p for p, _ in google.forms].count("/revoke") == 1


async def test_a_sign_in_cannot_be_finished_as_another_provider(auth: OAuthAccounts, google: FakeGoogle) -> None:
    state = query(await auth.start("spotify"))["state"]
    with pytest.raises(SignInError, match="expired"):
        await auth.finish("google", state, "code-1")
    assert google.forms == []


async def test_spotify_uses_the_loopback_address_and_no_secret(auth: OAuthAccounts, google: FakeGoogle) -> None:
    q = query(await auth.start("spotify"))
    assert q["redirect_uri"] == "http://127.0.0.1:3000/settings/spotify"  # Spotify refuses "localhost"
    google.token_body["scope"] = q["scope"]
    await auth.finish("spotify", q["state"], "code-1")
    form = google.forms[0][1]
    assert form["redirect_uri"] == q["redirect_uri"] and "client_secret" not in form
    assert await auth.disconnect("spotify") == "unsupported"  # it has no way to revoke


async def test_microsoft_permissions_come_back_spelled_differently(auth: OAuthAccounts, google: FakeGoogle) -> None:
    q = query(await auth.start("outlook"))
    assert "offline_access" in q["scope"]
    google.token_body["scope"] = "https://graph.microsoft.com/Mail.Read mail.send Calendars.Read"
    assert await auth.finish("microsoft", q["state"], "code-1") == "outlook"


async def test_twitch_lists_scopes_and_words_a_dead_token_its_own_way(
    auth: OAuthAccounts, google: FakeGoogle, clock: Clock, vault: CredentialVault
) -> None:
    q = query(await auth.start("twitch"))
    google.token_body["scope"] = ["user:read:follows"]
    await auth.finish("twitch", q["state"], "code-1")
    clock.now = NOW + timedelta(hours=5)
    google.token_status, google.token_body = 400, {"status": 400, "message": "Invalid refresh token"}
    with pytest.raises(SignInError, match="reconnect"):
        await auth.access_token("twitch")
    assert await vault.load("twitch") is None
