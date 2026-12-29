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
CATCH_UP = "catch_up"  # the lights and what he missed when he's back
ROUTINES = "routines"  # asking for what he usually does about now
LOOKS = "looks"  # seeing what's in the window he's in, not just what it's called
FINDS = "finds"  # putting what he has to do on her list, from his accounts and pages
EYES = "eyes"  # the camera in his room (ADR 0035)
DEFAULTS = {
    EYES: False,
    NAME_ONLY: False,
    PREPARES: True,
    BOOKENDS: True,
    OFFERS: True,
    CATCH_UP: True,
    ROUTINES: True,
    LOOKS: True,
    FINDS: True,
}


def is_on(session: Session, name: str) -> bool:
    kept = prompts_repo.kept(session, SETTING).get(name)
    return DEFAULTS[name] if kept is None else kept == "on"


def switch(session: Session, name: str, on: bool, *, at: datetime) -> None:
    prompts_repo.put_kept(session, SETTING, name, "on" if on else "off", at=at)
