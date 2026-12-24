"""Builds the stable profile block from identity.profile, personality, aesthetics and context.

The block sits in the cached prompt prefix, so it must be byte-identical for the
same data: fixed section and column order, no timestamps, no bookkeeping columns.
"""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import Table, insert, select, update
from sqlalchemy.orm import Session

from thea_db.models.identity import Aesthetics, Context, Personality, Profile

_SECTIONS: tuple[tuple[str, Table], ...] = (
    ("Profile", cast(Table, Profile.__table__)),
    ("Personality", cast(Table, Personality.__table__)),
    ("Aesthetics", cast(Table, Aesthetics.__table__)),
    ("Context", cast(Table, Context.__table__)),
)
_SKIP_COLUMNS = frozenset({"id", "updated_at", "created_at"})


def _render(value: Any) -> str | None:
    if value is None or value == "" or value == []:
        return None
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple)):
        items = [str(v) for v in value if v not in (None, "")]
        return ", ".join(items) or None
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return " ".join(str(value).split())  # one line per field


def get_profile_block(session: Session) -> str:
    sections: list[str] = []
    for title, table in _SECTIONS:
        row = session.execute(select(table).order_by(table.c.id).limit(1)).mappings().first()
        if row is None:
            continue
        lines = []
        for column in table.columns:
            if column.name in _SKIP_COLUMNS:
                continue
            rendered = _render(row[column.name])
            if rendered is not None:
                lines.append(f"{column.name.replace('_', ' ')}: {rendered}")
        if lines:
            sections.append(f"## {title}\n" + "\n".join(lines))
    return "\n\n".join(sections)


# The part of identity.context THEA keeps current herself (docs/memory.md, narrative layer). Every
# other column is Zach's own and is never written by her.
LIVING_FIELDS = ("current_headspace", "current_focus", "current_challenges", "energy_level")
_context = cast(Table, Context.__table__)


def get_living_context(session: Session) -> dict[str, Any]:
    row = session.execute(select(_context).order_by(_context.c.id).limit(1)).mappings().first()
    return {f: (row[f] if row is not None else None) for f in LIVING_FIELDS}


def set_living_context(session: Session, values: dict[str, Any], *, now: datetime) -> None:
    """Write only LIVING_FIELDS into the first context row (the one the prompt reads), creating it if needed."""
    living = {f: values[f] for f in LIVING_FIELDS if f in values}
    first = session.execute(select(_context.c.id).order_by(_context.c.id).limit(1)).scalar()
    if first is None:
        session.execute(insert(_context).values(**living, updated_at=now))
    else:
        session.execute(update(_context).where(_context.c.id == first).values(**living, updated_at=now))
