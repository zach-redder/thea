"""Loads active thea.prompts rows.

Order is by id so the assembled system prompt is byte-stable (prompt caching).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from sqlalchemy import Table, select
from sqlalchemy.orm import Session

from thea_db.models.thea import Prompts

_prompts = cast(Table, Prompts.__table__)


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
