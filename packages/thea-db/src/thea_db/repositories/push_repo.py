"""Devices that get notifications (thea.push_subscriptions). Callers own the transaction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import cast

from sqlalchemy import Table, delete, insert, select
from sqlalchemy.orm import Session

from thea_db.models.thea import PushSubscriptions

_subs = cast(Table, PushSubscriptions.__table__)


@dataclass(frozen=True)
class Device:
    endpoint: str
    p256dh: str
    auth: str
    name: str | None


def devices(session: Session) -> list[Device]:
    rows = session.execute(select(_subs).order_by(_subs.c.id)).mappings()
    return [Device(r["endpoint"], r["p256dh"], r["auth"], r["device"]) for r in rows]


def save(session: Session, device: Device, *, at: datetime) -> None:
    """Add a device, or replace its keys if it's already known."""
    remove(session, device.endpoint)
    session.execute(
        insert(_subs).values(
            endpoint=device.endpoint, p256dh=device.p256dh, auth=device.auth, device=device.name, created_at=at
        )
    )


def remove(session: Session, endpoint: str) -> None:
    session.execute(delete(_subs).where(_subs.c.endpoint == endpoint))
