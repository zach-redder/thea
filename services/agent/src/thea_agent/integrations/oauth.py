"""Signing in to accounts (OAuth 2.0 code flow, with PKCE where offered) and keeping access tokens fresh.

`start` gives the web app the provider's sign-in URL; the provider sends the browser back to the web app,
which hands the code to `finish` through the authenticated API. A `state` we issued is required and works
once, so a stray or forged callback can't attach someone else's account. Tokens live only in the vault
(ADR 0009), one credential per thea.integrations row: Google Calendar and Gmail are separate sign-ins, so
Zach decides about each.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import secrets
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlencode, urlsplit, urlunsplit

import httpx

from thea_agent.integrations.credentials import Credential, CredentialVault, VaultLocked
from thea_agent.tools.registry import ToolFailure
from thea_db.oauth_state_store import OAuthStateStore

logger = logging.getLogger(__name__)

# thea.integrations names
CALENDAR = "google_calendar"
GMAIL = "gmail"
DRIVE = "google_drive"
CONTACTS = "google_contacts"
YOUTUBE = "youtube"
OUTLOOK = "outlook"
SPOTIFY = "spotify"
TWITCH = "twitch"

REFRESH_MARGIN = timedelta(minutes=2)  # refresh before it dies mid-request
TIMEOUT_S = 10.0

# revoked: the provider confirmed. unconfirmed: it couldn't be told. kept: other connected accounts share
# the grant, so revoking would cut them off too. unsupported: the provider has no way to revoke.
Revocation = Literal["revoked", "unconfirmed", "kept", "unsupported"]


class SignInError(ToolFailure):
    """Safe to show as is: never contains a token or the provider's raw response."""


@dataclass(frozen=True)
class Product:
    label: str
    permission: str  # how the sign-in page's checkbox is described to him
    scopes: tuple[str, ...]


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    authorize_url: str
    token_url: str
    products: Mapping[str, Product]  # by thea.integrations name
    revoke_url: str | None = None
    extra: Mapping[str, str] = field(default_factory=dict)  # sent with the authorize request
    extra_scopes: tuple[str, ...] = ()  # asked for, but not listed among the granted ones
    pkce: bool = True
    uses_secret: bool = True
    loopback_ip: bool = False  # refuses http://localhost, accepts http://127.0.0.1


@dataclass(frozen=True, repr=False)  # no repr: it would print the secret
class AppKeys:
    client_id: str
    client_secret: str | None = None


_G = "https://www.googleapis.com/auth/"
PROVIDERS = {
    p.name: p
    for p in (
        Provider(
            "google",
            "Google",
            "https://accounts.google.com/o/oauth2/v2/auth",
            "https://oauth2.googleapis.com/token",
            {
                CALENDAR: Product("Google Calendar", "calendar", (f"{_G}calendar.events",)),
                GMAIL: Product("Gmail", "email", (f"{_G}gmail.readonly", f"{_G}gmail.compose")),
                DRIVE: Product("Google Drive", "Drive", (f"{_G}drive.readonly", f"{_G}drive.file")),
                CONTACTS: Product("Google Contacts", "contacts", (f"{_G}contacts.readonly",)),
                YOUTUBE: Product("YouTube", "YouTube", (f"{_G}youtube.readonly",)),
            },
            revoke_url="https://oauth2.googleapis.com/revoke",
            # Google only sends a refresh token for offline access, and only when it asks for consent.
            extra={"access_type": "offline", "prompt": "consent"},
        ),
        Provider(
            "microsoft",
            "Microsoft",
            "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
            "https://login.microsoftonline.com/common/oauth2/v2.0/token",
            {OUTLOOK: Product("Outlook", "mail and calendar", ("Mail.Read", "Mail.Send", "Calendars.Read"))},
            extra_scopes=("offline_access",),
        ),
        Provider(
            "spotify",
            "Spotify",
            "https://accounts.spotify.com/authorize",
            "https://accounts.spotify.com/api/token",
            {SPOTIFY: Product("Spotify", "playback", ("user-read-playback-state", "user-modify-playback-state"))},
            uses_secret=False,
            loopback_ip=True,
        ),
        Provider(
            "twitch",
            "Twitch",
            "https://id.twitch.tv/oauth2/authorize",
            "https://id.twitch.tv/oauth2/token",
            {TWITCH: Product("Twitch", "follows", ("user:read:follows",))},
            revoke_url="https://id.twitch.tv/oauth2/revoke",
            pkce=False,
        ),
    )
}
_BY_INTEGRATION = {name: p for p in PROVIDERS.values() for name in p.products}


def _granted(raw: object) -> set[str]:
    """Scopes from a token response: a string or a list, in whatever case, Microsoft's sometimes as URLs."""
    items = raw if isinstance(raw, list) else str(raw or "").split()
    return {str(s).removeprefix("https://graph.microsoft.com/").casefold() for s in items}


def _is_dead(status: int, data: dict[str, Any]) -> bool:
    """The refresh token itself is finished, as opposed to an outage: only he can fix it."""
    if status not in (400, 401):
        return False
    return data.get("error") == "invalid_grant" or "invalid refresh token" in str(data.get("message", "")).lower()


class OAuthAccounts:
    def __init__(
        self,
        apps: Mapping[str, AppKeys],
        web_base_url: str,
        vault: CredentialVault,
        states: OAuthStateStore,
        http: httpx.AsyncClient,
        *,
        clock: Callable[[], datetime],
    ) -> None:
        self._apps = apps
        self._web = web_base_url.rstrip("/")
        self._vault = vault
        self._states = states
        self._http = http
        self._clock = clock
        # One at a time per account: two refreshes, or a refresh racing a disconnect, could store a dead token.
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def configured(self, integration: str) -> bool:
        provider = _BY_INTEGRATION.get(integration)
        return provider is not None and self._app(provider) is not None and self._vault.unlocked

    def client_id(self, integration: str) -> str:
        """Public app id; some APIs want it next to the token."""
        app = self._app(self._provider(integration))
        return app.client_id if app else ""

    def _app(self, provider: Provider) -> AppKeys | None:
        app = self._apps.get(provider.name)
        return app if app and app.client_id and (app.client_secret or not provider.uses_secret) else None

    def _provider(self, integration: str) -> Provider:
        provider = _BY_INTEGRATION.get(integration)
        if provider is None:
            raise SignInError("That account doesn't have a sign-in.")
        return provider

    def _require_app(self, provider: Provider) -> dict[str, str]:
        app = self._app(provider)
        if app is None:
            prefix = provider.name.upper()
            needed = f"{prefix}_CLIENT_ID" + (f" and {prefix}_CLIENT_SECRET" if provider.uses_secret else "")
            raise SignInError(f"Set {needed} in .env, then restart the agent.")
        if not self._vault.unlocked:
            raise SignInError("Set CREDENTIAL_ENCRYPTION_KEY in .env, then restart the agent.")
        form = {"client_id": app.client_id}
        if provider.uses_secret and app.client_secret:
            form["client_secret"] = app.client_secret
        return form

    def _redirect_uri(self, provider: Provider) -> str:
        base = self._web
        parts = urlsplit(base)
        if provider.loopback_ip and parts.hostname == "localhost":
            # The page there sends the browser on to localhost, where the web app holds its token.
            base = urlunsplit(parts._replace(netloc=parts.netloc.replace("localhost", "127.0.0.1", 1)))
        return f"{base}/settings/{provider.name}"

    async def start(self, integration: str) -> str:
        provider = self._provider(integration)
        app = self._require_app(provider)
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        await self._states.put(provider.name, state, f"{integration} {verifier}")
        params = {
            "client_id": app["client_id"],
            "redirect_uri": self._redirect_uri(provider),
            "response_type": "code",
            "scope": " ".join((*provider.products[integration].scopes, *provider.extra_scopes)),
            "state": state,
            **provider.extra,
        }
        if provider.pkce:
            digest = hashlib.sha256(verifier.encode()).digest()
            params["code_challenge"] = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            params["code_challenge_method"] = "S256"
        return f"{provider.authorize_url}?{urlencode(params)}"

    async def finish(self, provider_name: str, state: str, code: str) -> str:
        """Complete a sign-in we started; returns the integration that is now connected."""
        provider = PROVIDERS.get(provider_name)
        if provider is None:
            raise SignInError("That isn't an account she can sign in to.")
        app = self._require_app(provider)
        started = await self._states.take(provider.name, state)
        if started is None:
            raise SignInError("That sign-in has expired or was already used. Start again from Settings.")
        integration, _, verifier = started.partition(" ")
        product = provider.products[integration]
        form = {
            **app,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self._redirect_uri(provider),
        }
        if provider.pkce:
            form["code_verifier"] = verifier
        status, data = await self._token(provider, form)
        if status != 200 or not data.get("access_token") or not data.get("refresh_token"):
            raise SignInError(f"{provider.label} didn't complete the sign-in. Start again from Settings.")
        granted = _granted(data.get("scope"))
        if not {s.casefold() for s in product.scopes} <= granted:  # Google gives each permission a checkbox
            raise SignInError(f"The {product.permission} permission wasn't ticked. Connect again and leave it on.")
        async with self._locks[integration]:
            await self._store(integration, data, str(data["refresh_token"]), " ".join(sorted(granted)))
        return integration

    async def access_token(self, integration: str) -> str:
        credential = await self._load(integration)
        if self._fresh(credential):
            return str(credential.bundle["access_token"])
        async with self._locks[integration]:
            credential = await self._load(integration)  # another caller may have refreshed while we waited
            if self._fresh(credential):
                return str(credential.bundle["access_token"])
            return await self._refresh(integration, credential)

    async def disconnect(self, integration: str) -> Revocation:
        """Forget the tokens here, and revoke them at the provider when that affects nothing else."""
        provider = self._provider(integration)
        async with self._locks[integration]:
            result: Revocation = "revoked"
            try:
                credential = await self._vault.load(integration)
            except VaultLocked:  # unreadable, so it can't be revoked, but it can still be deleted
                credential, result = None, "unconfirmed"
            if provider.revoke_url is None:
                result = "unsupported"
            elif credential is not None:
                result = (
                    "kept" if await self._shared(provider, integration) else await self._revoke(provider, credential)
                )
            await self._vault.forget(integration)
        if result == "unconfirmed":
            logger.warning("disconnected %s, but %s didn't confirm the revocation", integration, provider.label)
        return result

    async def _shared(self, provider: Provider, integration: str) -> bool:
        for other in provider.products:
            if other == integration:
                continue
            try:
                if await self._vault.load(other) is not None:
                    return True
            except VaultLocked:
                return True  # something is there; don't risk cutting it off
        return False

    async def _revoke(self, provider: Provider, credential: Credential) -> Revocation:
        form = {"token": str(credential.bundle["refresh_token"])}
        if provider.name == "twitch":  # Twitch revokes access tokens and wants the app id with them
            form = {"token": str(credential.bundle["access_token"]), "client_id": self._apps["twitch"].client_id}
        try:
            response = await self._http.post(str(provider.revoke_url), data=form, timeout=TIMEOUT_S)
        except httpx.HTTPError:
            return "unconfirmed"
        return "revoked" if response.status_code == 200 else "unconfirmed"

    def _fresh(self, credential: Credential) -> bool:
        return credential.expires_at is not None and credential.expires_at - REFRESH_MARGIN > self._clock()

    async def _load(self, integration: str) -> Credential:
        label = self._provider(integration).products[integration].label
        try:
            credential = await self._vault.load(integration)
        except VaultLocked as err:
            raise SignInError(f"The saved {label} sign-in can't be read; reconnect it in Settings.") from err
        if credential is None:
            raise SignInError(f"{label} isn't connected. Zach can connect it in Settings.")
        return credential

    async def _refresh(self, integration: str, credential: Credential) -> str:
        provider = self._provider(integration)
        refresh_token = str(credential.bundle["refresh_token"])
        status, data = await self._token(
            provider, {**self._require_app(provider), "grant_type": "refresh_token", "refresh_token": refresh_token}
        )
        if _is_dead(status, data):
            await self._vault.forget(integration, status="expired")
            label = provider.products[integration].label
            raise SignInError(f"The {label} sign-in has expired. Zach needs to reconnect it in Settings.")
        if status != 200 or not data.get("access_token"):
            raise SignInError(f"{provider.label} didn't answer.")
        # Some providers replace the refresh token here and some leave it out; keep the newest one we have.
        await self._store(integration, data, str(data.get("refresh_token") or refresh_token), credential.scopes)
        return str(data["access_token"])

    async def _store(self, integration: str, data: dict[str, Any], refresh_token: str, scopes: str | None) -> None:
        await self._vault.save(
            integration,
            {"access_token": data["access_token"], "refresh_token": refresh_token},
            expires_at=self._clock() + timedelta(seconds=int(data.get("expires_in", 0))),
            scopes=scopes,
        )

    async def _token(self, provider: Provider, form: dict[str, str]) -> tuple[int, dict[str, Any]]:
        try:
            response = await self._http.post(provider.token_url, data=form, timeout=TIMEOUT_S)
        except httpx.HTTPError as err:
            raise SignInError(f"{provider.label} didn't answer.") from err
        try:
            data = response.json()
        except ValueError:
            data = {}
        return response.status_code, data if isinstance(data, dict) else {}
