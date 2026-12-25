"""Phrases that stand for a request (thea.phrases). Callers own the transaction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import cast

from sqlalchemy import Table, delete, insert, select, update
from sqlalchemy.orm import Session

from thea_contracts import phrase_key
from thea_db.models.thea import Phrases

_phrases = cast(Table, Phrases.__table__)
MAX_PHRASE_CHARS = 80


@dataclass(frozen=True)
class Phrase:
    id: int
    phrase: str
    request: str
    on_button: bool  # the phone's Action button does this one


def all_phrases(session: Session) -> list[Phrase]:
    rows = session.execute(select(_phrases).order_by(_phrases.c.id)).mappings()
    return [Phrase(r["id"], r["phrase"], r["request"], bool(r["on_button"])) for r in rows]


def add(session: Session, phrase: str, request: str, *, at: datetime, on_button: bool = False) -> Phrase:
    """The same words again replace what they meant. Only one phrase is on the button."""
    phrase, request, key = phrase.strip(), request.strip(), phrase_key(phrase)
    if not key or len(phrase) > MAX_PHRASE_CHARS:
        raise ValueError(f"A phrase needs words, and at most {MAX_PHRASE_CHARS} characters.")
    if not request:
        raise ValueError("Say what the phrase should do.")
    for old in all_phrases(session):
        if phrase_key(old.phrase) == key:
            remove(session, old.id)
    if on_button:
        session.execute(update(_phrases).values(on_button=False))
    new_id = session.execute(
        insert(_phrases)
        .values(phrase=phrase, request=request, on_button=on_button, created_at=at)
        .returning(_phrases.c.id)
    ).scalar_one()
    return Phrase(new_id, phrase, request, on_button)


def remove(session: Session, phrase_id: int) -> bool:
    gone = session.execute(delete(_phrases).where(_phrases.c.id == phrase_id).returning(_phrases.c.id)).first()
    return gone is not None


def request_for(session: Session, said: str) -> str | None:
    """What was meant, if the whole of what was said is one of the phrases."""
    key = phrase_key(said)
    if not key or len(said) > 2 * MAX_PHRASE_CHARS:
        return None
    return next((p.request for p in all_phrases(session) if phrase_key(p.phrase) == key), None)


def on_button(session: Session) -> Phrase | None:
    return next((p for p in all_phrases(session) if p.on_button), None)
