"""Which mode she's in, and when she was in which (thea.mode_changes). Callers own the transaction.

One row per stretch; the open one is now. No row yet means active.
"""

from __future__ import annotations

from datetime import datetime
from typing import cast

from sqlalchemy import Table, insert, or_, select, update
from sqlalchemy.orm import Session

from thea_db.models.thea import ModeChanges
from thea_db.repositories import config_repo

_modes = cast(Table, ModeChanges.__table__)

ACTIVE, PRIVATE, ASLEEP, OFF = "active", "private", "asleep", "off"
MODES = (ACTIVE, PRIVATE, ASLEEP, OFF)
UNREMEMBERED = (PRIVATE, OFF)  # nothing from these stretches ever becomes a memory


def switch(session: Session, mode: str, *, at: datetime, by: str) -> bool:
    """False if she already was. The privacy flag in thea.config moves in the same transaction."""
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode}")
    config = config_repo.get_config(session)
    if config is not None and config.mode == mode:
        return False
    session.execute(update(_modes).where(_modes.c.ended_at.is_(None)).values(ended_at=at))
    session.execute(insert(_modes).values(mode=mode, started_at=at, changed_by=by))
    config_repo.set_privacy(session, mode == PRIVATE)
    return True


def since(session: Session) -> datetime | None:
    return session.execute(
        select(_modes.c.started_at).where(_modes.c.ended_at.is_(None)).order_by(_modes.c.id.desc()).limit(1)
    ).scalar()


def began_since(session: Session, mode: str, since: datetime) -> list[datetime]:
    """When she went into this mode."""
    rows = session.execute(select(_modes.c.started_at).where(_modes.c.mode == mode, _modes.c.started_at >= since))
    return list(rows.scalars())


def unremembered_between(session: Session, begin: datetime, end: datetime) -> bool:
    """Whether any part of this time was private or off."""
    found = session.execute(
        select(_modes.c.id)
        .where(
            _modes.c.mode.in_(UNREMEMBERED),
            _modes.c.started_at < end,
            or_(_modes.c.ended_at.is_(None), _modes.c.ended_at > begin),
        )
        .limit(1)
    ).first()
    return found is not None
