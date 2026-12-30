"""Loads active thea.prompts rows.

Order is by id so the assembled system prompt is byte-stable (prompt caching).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import cast

from sqlalchemy import Table, delete, insert, select
from sqlalchemy.orm import Session

from thea_db.models.thea import Prompts

_prompts = cast(Table, Prompts.__table__)
PREFERENCE = "preference"  # rows in this context are Zach's own words, not hers


@dataclass(frozen=True)
class PromptRow:
    id: int
    name: str
    context: str | None
    prompt: str


def active_prompts(session: Session, context: str | None = None) -> list[PromptRow]:
    """Active prompts, optionally only those for one `context` (e.g. 'global', 'wardrobe')."""
    query = select(_prompts).where(_prompts.c.active.is_(True)).order_by(_prompts.c.id)
    if context is not None:
        query = query.where(_prompts.c.context == context)
    return [
        PromptRow(id=r["id"], name=r["name"], context=r["context"], prompt=r["prompt"])
        for r in session.execute(query).mappings()
    ]


def active_prompt(session: Session, name: str) -> PromptRow | None:
    query = (
        select(_prompts).where(_prompts.c.active.is_(True), _prompts.c.name == name).order_by(_prompts.c.id).limit(1)
    )
    r = session.execute(query).mappings().first()
    return None if r is None else PromptRow(id=r["id"], name=r["name"], context=r["context"], prompt=r["prompt"])


def preferences(session: Session) -> list[PromptRow]:
    """How Zach asked her to be, oldest first."""
    return active_prompts(session, PREFERENCE)


def add_preference(session: Session, text: str, *, at: datetime) -> PromptRow:
    new_id = session.execute(
        insert(_prompts)
        .values(name=PREFERENCE, context=PREFERENCE, prompt=text, active=True, updated_at=at)
        .returning(_prompts.c.id)
    ).scalar_one()
    return PromptRow(new_id, PREFERENCE, PREFERENCE, text)


def remove_preference(session: Session, preference_id: int) -> bool:
    """Only a preference: her own prompts have ids too."""
    gone = session.execute(
        delete(_prompts)
        .where(_prompts.c.id == preference_id, _prompts.c.context == PREFERENCE)
        .returning(_prompts.c.id)
    ).first()
    return gone is not None


def _kept_name(what: str, name: str) -> str:
    return f"{what}:{name}"  # so none of them can be taken for a prompt of hers


def kept(session: Session, what: str) -> dict[str, str]:
    """Things kept as rows of their own under a context of their own (protocols, switches): name -> text."""
    return {p.name.removeprefix(_kept_name(what, "")): p.prompt for p in active_prompts(session, what)}


def put_kept(session: Session, what: str, name: str, text: str, *, at: datetime) -> None:
    remove_kept(session, what, name)
    session.execute(
        insert(_prompts).values(name=_kept_name(what, name), context=what, prompt=text, active=True, updated_at=at)
    )


def remove_kept(session: Session, what: str, name: str) -> bool:
    gone = session.execute(
        delete(_prompts)
        .where(_prompts.c.context == what, _prompts.c.name == _kept_name(what, name))
        .returning(_prompts.c.id)
    ).first()
    return gone is not None
