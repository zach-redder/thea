"""Signing in to Google (OAuth 2.0 code flow with PKCE) and keeping the access token fresh.

`start` gives the web app a Google URL; Google sends the browser back to the web app, which hands the
code to `finish` through the authenticated API. A `state` we issued is required and works once, so a
stray or forged callback can't attach someone else's account. Tokens live only in the vault (ADR 0009).

Each integration name (google_calendar, later google_drive...) holds its own credential, because
thea.integrations has one row per product.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx

from thea_agent.integrations.credentials import Credential, CredentialVault, VaultLocked
from thea_agent.tools.registry import ToolFailure
from thea_db.oauth_state_store import OAuthStateStore

logger = logging.getLogger(__name__)

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 -- an address, not a secret
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
CALENDAR = "google_calendar"  # the thea.integrations row
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
REFRESH_MARGIN = timedelta(minutes=2)  # refresh before it dies mid-request
TIMEOUT_S = 10.0
_PROVIDER = "google"


class GoogleAuthError(ToolFailure):
    """Safe to show as is: never contains a token or Google's raw response."""


class GoogleAuth:
    def __init__(
        self,
        client_id: str | None,
        client_secret: str | None,
        redirect_uri: str,
        vault: CredentialVault,
        states: OAuthStateStore,
        http: httpx.AsyncClient,
        *,
        clock: Callable[[], datetime],
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._vault = vault
        self._states = states
        self._http = http
        self._clock = clock
        # One at a time: two refreshes, or a refresh racing a disconnect, could store a dead token.
        self._lock = asyncio.Lock()

    @property
    def configured(self) -> bool:
        return bool(self._client_id and self._client_secret) and self._vault.unlocked

    def _require_app(self) -> dict[str, str]:
        if not (self._client_id and self._client_secret):
            raise GoogleAuthError("Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env, then restart the agent.")
        if not self._vault.unlocked:
            raise GoogleAuthError("Set CREDENTIAL_ENCRYPTION_KEY in .env, then restart the agent.")
        return {"client_id": self._client_id, "client_secret": self._client_secret}

    async def start(self) -> str:
        app = self._require_app()
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        await self._states.put(_PROVIDER, state, verifier)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        params = {
            "client_id": app["client_id"],
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": CALENDAR_SCOPE,
            "access_type": "offline",
            "prompt": "consent",  # Google only sends a refresh token when it asks for consent
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{AUTHORIZE_URL}?{urlencode(params)}"

    async def finish(self, state: str, code: str) -> None:
        app = self._require_app()
        verifier = await self._states.take(_PROVIDER, state)
        if verifier is None:
            raise GoogleAuthError("That sign-in has expired or was already used. Start again from Settings.")
        status, data = await self._token(
            {
                **app,
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": self._redirect_uri,
            }
        )
        if status != 200 or not data.get("access_token") or not data.get("refresh_token"):
            raise GoogleAuthError("Google didn't complete the sign-in. Start again from Settings.")
        scopes = str(data.get("scope", ""))
        if CALENDAR_SCOPE not in scopes.split():  # each permission has its own checkbox on Google's page
            raise GoogleAuthError("The calendar permission wasn't ticked. Connect again and leave it on.")
        async with self._lock:
            await self._store(data, str(data["refresh_token"]), scopes)

    async def access_token(self, integration: str) -> str:
        credential = await self._load(integration)
        if self._fresh(credential):
            return str(credential.bundle["access_token"])
        async with self._lock:
            credential = await self._load(integration)  # another caller may have refreshed while we waited
            if self._fresh(credential):
                return str(credential.bundle["access_token"])
            return await self._refresh(integration, credential)

    async def disconnect(self, integration: str) -> bool:
        """Forget the tokens here and revoke them at Google. False if Google couldn't be told."""
        async with self._lock:
            revoked = True
            try:
                credential = await self._vault.load(integration)
            except VaultLocked:  # unreadable, so it can't be revoked, but it can still be deleted
                credential, revoked = None, False
            if credential is not None:
                token = str(credential.bundle["refresh_token"])
                try:
                    response = await self._http.post(REVOKE_URL, data={"token": token}, timeout=TIMEOUT_S)
                    revoked = response.status_code == 200
                except httpx.HTTPError:
                    revoked = False
            await self._vault.forget(integration)
        if not revoked:
            logger.warning("disconnected %s, but Google didn't confirm the revocation", integration)
        return revoked

    def _fresh(self, credential: Credential) -> bool:
        return credential.expires_at is not None and credential.expires_at - REFRESH_MARGIN > self._clock()

    async def _load(self, integration: str) -> Credential:
        try:
            credential = await self._vault.load(integration)
        except VaultLocked as err:
            raise GoogleAuthError("Google's saved sign-in can't be read; reconnect it in Settings.") from err
        if credential is None:
            raise GoogleAuthError("Google isn't connected. Zach can connect it in Settings.")
        return credential

    async def _refresh(self, integration: str, credential: Credential) -> str:
        refresh_token = str(credential.bundle["refresh_token"])
        status, data = await self._token(
            {**self._require_app(), "grant_type": "refresh_token", "refresh_token": refresh_token}
        )
        if status == 400 and data.get("error") == "invalid_grant":  # revoked or expired: only he can fix it
            await self._vault.forget(integration, status="expired")
            raise GoogleAuthError("Google's sign-in has expired. Zach needs to reconnect it in Settings.")
        if status != 200 or not data.get("access_token"):
            raise GoogleAuthError("Google didn't answer.")
        # Google usually leaves out the refresh token here; keep the one we have.
        await self._store(data, str(data.get("refresh_token") or refresh_token), credential.scopes, integration)
        return str(data["access_token"])

    async def _store(
        self, data: dict[str, Any], refresh_token: str, scopes: str | None, integration: str = CALENDAR
    ) -> None:
        await self._vault.save(
            integration,
            {"access_token": data["access_token"], "refresh_token": refresh_token},
            expires_at=self._clock() + timedelta(seconds=int(data.get("expires_in", 0))),
            scopes=scopes,
        )

    async def _token(self, form: dict[str, str]) -> tuple[int, dict[str, Any]]:
        try:
            response = await self._http.post(TOKEN_URL, data=form, timeout=TIMEOUT_S)
        except httpx.HTTPError as err:
            raise GoogleAuthError("Google didn't answer.") from err
        try:
            data = response.json()
        except ValueError:
            data = {}
        return response.status_code, data if isinstance(data, dict) else {}
