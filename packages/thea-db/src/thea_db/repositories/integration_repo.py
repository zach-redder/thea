"""Connection status of every account in thea.integrations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from sqlalchemy import Table, select
from sqlalchemy.orm import Session

from thea_db.models.thea import Integrations

_integrations = cast(Table, Integrations.__table__)


@dataclass(frozen=True)
class IntegrationRow:
    name: str
    enabled: bool
    status: str


def list_integrations(session: Session) -> list[IntegrationRow]:
    rows = session.execute(
        select(_integrations.c.name, _integrations.c.enabled, _integrations.c.status)
        .where(_integrations.c.name.is_not(None))
        .order_by(_integrations.c.id)
    )
    return [IntegrationRow(r.name, bool(r.enabled), r.status or "not_configured") for r in rows]
