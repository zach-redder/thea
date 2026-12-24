"""thea.integration_credentials: one row per integration, replaced on refresh, deleted on disconnect."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert
from sqlalchemy.orm import Session

from thea_db.models.thea import Integrations
from thea_db.repositories import credential_repo

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)


def test_save_replaces_and_forget_removes(db_session: Session) -> None:
    db_session.execute(insert(Integrations).values(name="google_calendar", enabled=True, status="not_configured"))
    assert credential_repo.get(db_session, "google_calendar") is None

    credential_repo.save(db_session, "google_calendar", ciphertext="c1", expires_at=None, scopes="a", now=NOW)
    later = NOW + timedelta(hours=1)
    credential_repo.save(db_session, "google_calendar", ciphertext="c2", expires_at=later, scopes="a b", now=later)

    stored = credential_repo.get(db_session, "google_calendar")
    assert stored is not None
    assert (stored.ciphertext, stored.expires_at, stored.scopes) == ("c2", later, "a b")
    assert credential_repo.forget(db_session, "google_calendar") is True
    assert credential_repo.get(db_session, "google_calendar") is None
    assert credential_repo.forget(db_session, "google_calendar") is False


def test_unknown_integration_is_refused(db_session: Session) -> None:
    with pytest.raises(credential_repo.UnknownIntegration):
        credential_repo.save(db_session, "nope", ciphertext="x", expires_at=None, scopes=None, now=NOW)
