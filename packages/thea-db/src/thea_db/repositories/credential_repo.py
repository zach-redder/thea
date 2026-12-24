"""Encrypted account tokens (thea.integration_credentials, ADR 0009), one row per integration.

This layer only stores ciphertext; encryption and decryption happen in the agent, which holds the key.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import cast

from sqlalchemy import Table, delete, insert, select, update
from sqlalchemy.orm import Session

from thea_db.models.thea import IntegrationCredentials, Integrations

_creds = cast(Table, IntegrationCredentials.__table__)
_integrations = cast(Table, Integrations.__table__)


class UnknownIntegration(LookupError):
    """No thea.integrations row has that name."""


@dataclass(frozen=True)
class StoredCredential:
    integration: str
    ciphertext: str
    expires_at: datetime | None
    scopes: str | None
    updated_at: datetime | None


def _integration_id(session: Session, name: str) -> int:
    found = session.execute(select(_integrations.c.id).where(_integrations.c.name == name)).scalar()
    if found is None:
        raise UnknownIntegration(name)
    return int(found)


def get(session: Session, integration: str) -> StoredCredential | None:
    row = session.execute(
        select(_creds.c.token, _creds.c.expires_at, _creds.c.scopes, _creds.c.updated_at)
        .select_from(_creds.join(_integrations, _integrations.c.id == _creds.c.integration_id))
        .where(_integrations.c.name == integration)
        .order_by(_creds.c.id.desc())
        .limit(1)
    ).first()
    if row is None:
        return None
    return StoredCredential(integration, row.token, row.expires_at, row.scopes, row.updated_at)


def save(
    session: Session,
    integration: str,
    *,
    ciphertext: str,
    expires_at: datetime | None,
    scopes: str | None,
    now: datetime,
) -> None:
    """Replace the integration's token (a reconnect or a refresh). Locks the row so two refreshes can't interleave."""
    iid = _integration_id(session, integration)
    existing = session.execute(
        select(_creds.c.id)
        .where(_creds.c.integration_id == iid)
        .order_by(_creds.c.id.desc())
        .limit(1)
        .with_for_update()
    ).scalar()
    values = {"token": ciphertext, "expires_at": expires_at, "scopes": scopes, "updated_at": now}
    if existing is None:
        session.execute(insert(_creds).values(integration_id=iid, created_at=now, **values))
    else:
        session.execute(update(_creds).where(_creds.c.id == existing).values(**values))


def forget(session: Session, integration: str) -> bool:
    """Disconnect: delete every stored token for the integration. True if anything was removed."""
    iid = _integration_id(session, integration)
    removed = session.execute(delete(_creds).where(_creds.c.integration_id == iid).returning(_creds.c.id)).all()
    return bool(removed)


def set_status(session: Session, integration: str, status: str, now: datetime) -> None:
    session.execute(
        update(_integrations).where(_integrations.c.name == integration).values(status=status, updated_at=now)
    )
