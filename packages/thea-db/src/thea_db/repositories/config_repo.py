"""Reads the single thea.config row: models, voice, privacy and do-not-disturb settings.

Behavior lives here, not in .env (ADR 0008), so changing a model is an UPDATE.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Any, cast

from sqlalchemy import Table, select, update
from sqlalchemy.orm import Session

from thea_db.models.thea import Config, ModeChanges

_config = cast(Table, Config.__table__)
_modes = cast(Table, ModeChanges.__table__)


@dataclass(frozen=True)
class ConfigSnapshot:
    name: str | None
    default_model: str | None
    fast_model: str | None
    temperature: float | None
    max_context_tokens: int | None
    max_response_length: int | None
    response_style: str | None
    voice: str | None
    location: str | None
    timezone: str | None
    units: str | None
    privacy_mode: bool
    do_not_disturb: bool
    wake_word: str | None = None
    is_listening: bool = False  # the switch for every room microphone
    mode: str = "active"  # active, private, asleep or off (mode_repo.py)
    morning_brief_at: time | None = None  # on his clock; None: no brief
    comments_unasked: bool = True  # whether she may remark on what he's doing (runtime/companion.py)
    do_not_disturb_start: time | None = None  # on his clock; nothing unasked is said out loud from here
    do_not_disturb_end: time | None = None


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


def get_config(session: Session) -> ConfigSnapshot | None:
    row = session.execute(select(_config).order_by(_config.c.id).limit(1)).mappings().first()
    if row is None:
        return None
    mode = session.execute(
        select(_modes.c.mode).where(_modes.c.ended_at.is_(None)).order_by(_modes.c.id.desc()).limit(1)
    ).scalar()
    private = bool(row["privacy_mode"]) or mode == "private"
    if mode is None or mode == "active":  # the flag may have been set by hand
        mode = "private" if private else "active"
    return ConfigSnapshot(
        name=row["name"],
        default_model=row["default_model"],
        fast_model=row["fast_model"],
        temperature=_float(row["temperature"]),
        max_context_tokens=row["max_context_tokens"],
        max_response_length=row["max_response_length"],
        response_style=row["response_style"],
        voice=row["voice"],
        location=row["location"],
        timezone=row["timezone"],
        units=row["units"],
        privacy_mode=private,
        do_not_disturb=bool(row["do_not_disturb"]),
        wake_word=row["wake_word"],
        is_listening=bool(row["is_listening"]),
        mode=mode,
        morning_brief_at=row["morning_brief_at"],
        comments_unasked=row["comments_unasked"] is not False,
        do_not_disturb_start=row["do_not_disturb_start"],
        do_not_disturb_end=row["do_not_disturb_end"],
    )


def set_listening(session: Session, on: bool) -> None:
    first = select(_config.c.id).order_by(_config.c.id).limit(1).scalar_subquery()
    session.execute(update(_config).where(_config.c.id == first).values(is_listening=on))


def set_morning_brief(session: Session, at: time | None) -> None:
    first = select(_config.c.id).order_by(_config.c.id).limit(1).scalar_subquery()
    session.execute(update(_config).where(_config.c.id == first).values(morning_brief_at=at))


def set_comments_unasked(session: Session, on: bool) -> None:
    first = select(_config.c.id).order_by(_config.c.id).limit(1).scalar_subquery()
    session.execute(update(_config).where(_config.c.id == first).values(comments_unasked=on))


def set_privacy(session: Session, on: bool) -> None:
    """Follows the mode; only mode_repo.switch calls this."""
    first = select(_config.c.id).order_by(_config.c.id).limit(1).scalar_subquery()
    session.execute(update(_config).where(_config.c.id == first).values(privacy_mode=on))
