"""The people, projects and goals a memory can be linked to (thea.memories.related_table/related_id)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import Table, select
from sqlalchemy.orm import Session

from thea_db.models.identity import Goals, Projects, Relationships


@dataclass(frozen=True)
class Entity:
    table: str  # schema-qualified, as stored in thea.memories.related_table
    id: int
    name: str


# related_table value -> (table, column holding the display name)
_ENTITY_TABLES: dict[str, tuple[Table, Any]] = {
    "identity.relationships": (
        cast(Table, Relationships.__table__),
        cast(Table, Relationships.__table__).c.name,
    ),
    "identity.projects": (cast(Table, Projects.__table__), cast(Table, Projects.__table__).c.project_name),
    "identity.goals": (cast(Table, Goals.__table__), cast(Table, Goals.__table__).c.goal),
}
ENTITY_TABLES = tuple(_ENTITY_TABLES)


def directory(session: Session) -> list[Entity]:
    """Every linkable entity, grouped by table then id (stable order, so prompts built from it are too)."""
    found: list[Entity] = []
    for name, (table, label) in _ENTITY_TABLES.items():
        for r in session.execute(select(table.c.id, label.label("name")).order_by(table.c.id)):
            if r.name:
                found.append(Entity(name, int(r.id), str(r.name)))
    return found


def exists(session: Session, table: str, entity_id: int) -> bool:
    entry = _ENTITY_TABLES.get(table)
    if entry is None:
        return False
    target = entry[0]
    return session.execute(select(target.c.id).where(target.c.id == entity_id)).first() is not None
