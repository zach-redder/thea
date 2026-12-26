"""Small switches of hers that have no column of their own in thea.config: kept rows, like the protocols (ADR 0028)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from thea_db.repositories import prompts_repo

SETTING = "setting"
NAME_ONLY = "name_only"  # off: she may answer what sounds meant for her
PREPARES = "prepares"  # opening what he needs, and leaving replies in his drafts
BOOKENDS = "bookends"  # a word in the morning and a wrap-up in the evening
OFFERS = "offers"  # asking whether to start the protocol that goes with what he's doing
DEFAULTS = {NAME_ONLY: False, PREPARES: True, BOOKENDS: True, OFFERS: True}


def is_on(session: Session, name: str) -> bool:
    kept = prompts_repo.kept(session, SETTING).get(name)
    return DEFAULTS[name] if kept is None else kept == "on"


def switch(session: Session, name: str, on: bool, *, at: datetime) -> None:
    prompts_repo.put_kept(session, SETTING, name, "on" if on else "off", at=at)
