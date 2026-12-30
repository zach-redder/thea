"""The credential vault: encrypts account tokens before they reach Postgres (ADR 0009).

Tokens are a JSON bundle (access token, refresh token, ...) sealed with Fernet (AES-128-CBC + HMAC).
The key is CREDENTIAL_ENCRYPTION_KEY in .env. Without it nothing can be connected, and stored tokens
stay unreadable, which is the point: a database dump alone doesn't expose accounts.
Tokens are never logged, returned by the API or put in a prompt; integrations hand tools a client.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session, sessionmaker

from thea_db.db import transaction
from thea_db.repositories import credential_repo


class VaultLocked(RuntimeError):
    """No encryption key configured, or the stored token was sealed with a different key."""


@dataclass(frozen=True)
class Credential:
    bundle: dict[str, Any]
    expires_at: datetime | None
    scopes: str | None


class CredentialVault:
    def __init__(
        self, key: str | None, session_factory: sessionmaker[Session], *, clock: Callable[[], datetime]
    ) -> None:
        self._fernet = Fernet(key.encode()) if key else None
        self._factory = session_factory
        self._clock = clock

    @property
    def unlocked(self) -> bool:
        return self._fernet is not None

    def _require(self) -> Fernet:
        if self._fernet is None:
            raise VaultLocked("CREDENTIAL_ENCRYPTION_KEY is not set")
        return self._fernet

    async def load(self, integration: str) -> Credential | None:
        """The stored credential, or None if the account isn't connected. Raises VaultLocked if it can't be read."""
        fernet = self._require()

        def read() -> credential_repo.StoredCredential | None:
            with transaction(self._factory) as session:
                return credential_repo.get(session, integration)

        stored = await asyncio.to_thread(read)
        if stored is None:
            return None
        try:
            bundle = json.loads(fernet.decrypt(stored.ciphertext.encode()))
        except InvalidToken as err:  # rotated or wrong key: reconnecting is the fix, never a crash loop
            raise VaultLocked(f"stored {integration} token can't be decrypted with this key") from err
        return Credential(bundle, stored.expires_at, stored.scopes)

    async def save(
        self, integration: str, bundle: dict[str, Any], *, expires_at: datetime | None = None, scopes: str | None = None
    ) -> None:
        ciphertext = self._require().encrypt(json.dumps(bundle).encode()).decode()

        def write() -> None:
            now = self._clock()
            with transaction(self._factory) as session:
                credential_repo.save(
                    session, integration, ciphertext=ciphertext, expires_at=expires_at, scopes=scopes, now=now
                )
                credential_repo.set_status(session, integration, "connected", now)

        await asyncio.to_thread(write)

    async def forget(self, integration: str, *, status: str = "not_configured") -> bool:
        def drop() -> bool:
            with transaction(self._factory) as session:
                removed = credential_repo.forget(session, integration)
                credential_repo.set_status(session, integration, status, self._clock())
                return removed

        return await asyncio.to_thread(drop)
