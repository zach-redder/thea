"""Reads the single thea.config row: models, voice, privacy and do-not-disturb settings.

Behavior lives here, not in .env (ADR 0008), so changing a model is an UPDATE.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import Table, select, update
from sqlalchemy.orm import Session

from thea_db.models.thea import Config

_config = cast(Table, Config.__table__)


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


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


def get_config(session: Session) -> ConfigSnapshot | None:
    row = session.execute(select(_config).order_by(_config.c.id).limit(1)).mappings().first()
    if row is None:
        return None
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
        privacy_mode=bool(row["privacy_mode"]),
        do_not_disturb=bool(row["do_not_disturb"]),
        wake_word=row["wake_word"],
        is_listening=bool(row["is_listening"]),
    )


def set_listening(session: Session, on: bool) -> None:
    first = select(_config.c.id).order_by(_config.c.id).limit(1).scalar_subquery()
    session.execute(update(_config).where(_config.c.id == first).values(is_listening=on))
