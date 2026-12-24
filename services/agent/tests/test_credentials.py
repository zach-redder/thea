"""The credential vault seals tokens before storage and refuses to work without its key."""

from datetime import UTC, datetime

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import insert, select
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.integrations.credentials import CredentialVault, VaultLocked
from thea_db.models.thea import IntegrationCredentials, Integrations

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)
SECRET = "synthetic-access-token-123"


@pytest.fixture
def integration(db_session: Session) -> None:
    db_session.execute(insert(Integrations).values(name="github", enabled=True, status="not_configured"))


async def test_tokens_are_encrypted_at_rest_and_round_trip(
    integration: None, db_session: Session, db_session_factory: sessionmaker[Session]
) -> None:
    vault = CredentialVault(Fernet.generate_key().decode(), db_session_factory, clock=lambda: NOW)
    await vault.save("github", {"access_token": SECRET}, scopes="repo:read")

    raw = db_session.execute(select(IntegrationCredentials.token)).scalar_one()
    assert SECRET not in raw  # a dump of the table reveals nothing
    status = db_session.execute(select(Integrations.status).where(Integrations.name == "github")).scalar_one()
    assert status == "connected"

    loaded = await vault.load("github")
    assert loaded is not None and loaded.bundle == {"access_token": SECRET} and loaded.scopes == "repo:read"

    assert await vault.forget("github") is True
    assert await vault.load("github") is None


async def test_a_different_key_or_no_key_cannot_read(
    integration: None, db_session_factory: sessionmaker[Session]
) -> None:
    await CredentialVault(Fernet.generate_key().decode(), db_session_factory, clock=lambda: NOW).save(
        "github", {"access_token": SECRET}
    )
    with pytest.raises(VaultLocked):
        await CredentialVault(Fernet.generate_key().decode(), db_session_factory, clock=lambda: NOW).load("github")
    locked = CredentialVault(None, db_session_factory, clock=lambda: NOW)
    assert not locked.unlocked
    with pytest.raises(VaultLocked):
        await locked.save("github", {"access_token": SECRET})
