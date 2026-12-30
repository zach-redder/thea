"""Zach's own records, for her to look up and keep current: goals, projects, belongings, wardrobe, routines...

Finances and health aren't here on purpose, nor are device addresses, plates, policies, prices and vectors, nor
her own notes in identity.context. Of `SINGLE` kinds there's one record. Callers own the transaction.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, cast

from sqlalchemy import ARRAY, Boolean, Date, Integer, Table, Text, delete, insert, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from thea_db.models import environment, identity, wardrobe
from thea_db.repositories.profile_context_repo import LIVING_FIELDS

_rooms = cast(Table, environment.Rooms.__table__)
_HIDDEN = {
    "id",
    "embedding",
    "updated_at",
    "device_address",
    "integration_id",
    "purchase_price",
    "room_id",
    "shoe_id",
    "clothing_ids",
    "jewelry_ids",
    "accessory_ids",
    "related_projects",
    "vin",
    "license_plate",
    "insurance_provider",
    "insurance_policy",
    "financial_situation",
    *LIVING_FIELDS,
}
# kind -> (table, the column that names a record)
_KINDS: dict[str, tuple[Table, str | None]] = {
    kind: (cast(Table, model.__table__), label)
    for kind, model, label in (
        ("profile", identity.Profile, None),
        ("personality", identity.Personality, None),
        ("style", identity.Aesthetics, None),
        ("situation", identity.Context, None),
        ("people", identity.Relationships, "name"),
        ("interests", identity.Interests, "interest_name"),
        ("goals", identity.Goals, "goal"),
        ("projects", identity.Projects, "project_name"),
        ("skills", identity.Skills, "skill_name"),
        ("routines", identity.Routines, "routine_name"),
        ("places", environment.Locations, "name"),
        ("rooms", environment.Rooms, "name"),
        ("items", environment.Items, "item_name"),
        ("devices", environment.Devices, "name"),
        ("vehicles", environment.Vehicles, "model"),
        ("documents", environment.Documents, "name"),
        ("supplies", environment.Supplies, "name"),
        ("food", environment.Food, "name"),
        ("clothing", wardrobe.Clothing, "name"),
        ("shoes", wardrobe.Shoes, "name"),
        ("jewelry", wardrobe.Jewelry, "name"),
        ("accessories", wardrobe.Accessories, "name"),
        ("outfits", wardrobe.Outfits, "name"),
    )
}
KINDS = tuple(_KINDS)
SINGLE = frozenset(kind for kind, (_, label) in _KINDS.items() if label is None)
_HELD_BY_OTHERS = {"routines": "its history would be lost; make it inactive instead", "rooms": "things are kept in it"}
MAX_TEXT = 2000
MAX_ROWS = 1000  # per kind; one person's things


class BadRecord(ValueError):
    """What's wrong with it, in words that can be shown."""


@dataclass(frozen=True)
class Record:
    kind: str
    id: int
    fields: dict[str, Any]  # only what's filled in


def fields_of(kind: str) -> list[str]:
    """What can be read and written, the name first."""
    table, label = _table(kind)
    names = [*([label] if label else []), *(c.name for c in table.columns if c.name not in _HIDDEN | {label})]
    return [*names, "room"] if "room_id" in table.c else names


def type_of(kind: str, name: str) -> str:
    """text, words, number, yes_no, date, or other for what only she can write."""
    if name == "room":
        return "text"
    column = _table(kind)[0].c[name].type
    known = ((ARRAY, "words"), (Boolean, "yes_no"), (Integer, "number"), (Date, "date"), (JSONB, "other"))
    return next((word for type_, word in known if isinstance(column, type_)), "text")


def _table(kind: str) -> tuple[Table, str | None]:
    if kind not in _KINDS:
        raise BadRecord(f"There's no '{kind}' here. Kinds: {', '.join(KINDS)}.")
    return _KINDS[kind]


def search(session: Session, *, kind: str | None, query: str | None, limit: int) -> list[Record]:
    """Records whose kind or fields contain every word of the query. No query: everything of that kind."""
    words = (query or "").casefold().split()
    rooms = {r.id: r.name for r in session.execute(select(_rooms.c.id, _rooms.c.name))}
    found: list[Record] = []
    for name in [kind] if kind else KINDS:
        table, _ = _table(name)
        for row in session.execute(select(table).order_by(table.c.id).limit(MAX_ROWS)).mappings():
            shown = {f: row[f] for f in fields_of(name) if f != "room" and row[f] not in (None, "", [], {})}
            if room := rooms.get(row.get("room_id")):
                shown["room"] = room
            text = f"{name} {' '.join(str(v) for v in shown.values())}".casefold()
            if (shown or name not in SINGLE) and all(w in text for w in words):
                found.append(Record(name, row["id"], shown))
                if len(found) == limit:
                    return found
    return found


def _value(name: str, column: Any, value: Any) -> Any:
    kind = column.type
    if value is None:
        if not column.nullable:
            raise BadRecord(f"{name} can't be empty.")
        return None
    if isinstance(kind, ARRAY):
        if isinstance(value, list) and all(isinstance(v, str) for v in value):
            return value
        raise BadRecord(f"{name} is a list of words.")
    if isinstance(kind, JSONB):
        if isinstance(value, list | dict):
            return value
        raise BadRecord(f"{name} is a list or an object.")
    if isinstance(kind, Boolean):
        if isinstance(value, bool):
            return value
        raise BadRecord(f"{name} is true or false.")
    if isinstance(kind, Integer):
        if isinstance(value, int) and not isinstance(value, bool) and abs(value) < 2**31:
            return value
        raise BadRecord(f"{name} is a whole number.")
    if isinstance(kind, Date):
        try:
            return date.fromisoformat(str(value))
        except ValueError as err:
            raise BadRecord(f"{name} is a date: YYYY-MM-DD.") from err
    if isinstance(kind, Text) and isinstance(value, str) and len(value) <= MAX_TEXT:
        return " ".join(value.split())
    raise BadRecord(f"{name} is text, at most {MAX_TEXT} characters.")


def save(session: Session, kind: str, record_id: int | None, fields: Mapping[str, Any]) -> int:
    """Adds one, or changes only the given fields of an existing one."""
    table, label = _table(kind)
    allowed = fields_of(kind)
    if not fields:
        raise BadRecord("Nothing to save.")
    values: dict[str, Any] = {}
    for name, value in fields.items():
        if name not in allowed:
            raise BadRecord(f"{kind} have no '{name}'. Fields: {', '.join(allowed)}.")
        if name == "room":
            rooms = {str(r.name).casefold(): r.id for r in session.execute(select(_rooms.c.id, _rooms.c.name))}
            if value is not None and str(value).casefold() not in rooms:
                raise BadRecord(f"I don't know a room called {value}.")
            values["room_id"] = None if value is None else rooms[str(value).casefold()]
        else:
            values[name] = _value(name, table.c[name], value)
    if label is None and record_id is None:
        record_id = session.execute(select(table.c.id).order_by(table.c.id).limit(1)).scalar()
    if label and (record_id is None or label in values) and not values.get(label):
        raise BadRecord(f"It needs a name ({label}).")
    if "updated_at" in table.c:
        values["updated_at"] = datetime.now(UTC)
    if record_id is None:
        return int(session.execute(insert(table).values(values).returning(table.c.id)).scalar_one())
    changed = session.execute(update(table).where(table.c.id == record_id).values(values).returning(table.c.id)).first()
    if changed is None:
        raise BadRecord(f"There's no #{record_id} in {kind}.")
    return record_id


def remove(session: Session, kind: str, record_id: int) -> None:
    table, _ = _table(kind)
    if kind in _HELD_BY_OTHERS:
        raise BadRecord(f"I can't delete that: {_HELD_BY_OTHERS[kind]}.")
    if session.execute(delete(table).where(table.c.id == record_id).returning(table.c.id)).first() is None:
        raise BadRecord(f"There's no #{record_id} in {kind}.")


@dataclass(frozen=True)
class Known:
    lines: tuple[str, ...]
    missing: tuple[str, ...]


MOST_NAMED = 15
_OVER = frozenset({"done", "completed", "complete", "abandoned", "cancelled", "archived", "finished", "dropped"})
# What goes with every reply: kind, its heading, the field in brackets, and what to call it when there's nothing.
_IN_SHORT = (
    ("people", "People", "relationship_type", "people close to them"),
    ("interests", "Likes", "category", "interests"),
    ("goals", "Goals", "type", "goals"),
    ("projects", "Projects", "status", "projects"),
    ("routines", "Routines", "frequency", "routines"),
    ("places", "Places", "category", "favorite places"),
    ("personality", "", "", "personality"),
    ("style", "", "", "taste and style"),
)


def known(session: Session) -> Known:
    """The short version of what's on record, and what isn't yet. She looks up the rest when it matters."""
    lines, missing = [], []
    for kind, heading, detail, name in _IN_SHORT:
        label = _KINDS[kind][1]
        found = [
            r.fields
            for r in search(session, kind=kind, query=None, limit=MAX_ROWS)
            if str(r.fields.get("status", "")).casefold() not in _OVER and r.fields.get("is_active") is not False
        ]
        if not found:
            missing.append(name)
        elif label:  # the others are in the profile already
            found.sort(key=lambda f: (-int(f.get("closeness") or 0), not f.get("favorite")))
            named = [f"{f[label]} ({f[detail]})" if f.get(detail) else str(f[label]) for f in found[:MOST_NAMED]]
            more = f", and {len(found) - MOST_NAMED} more" if len(found) > MOST_NAMED else ""
            lines.append(f"{heading}: {', '.join(named)}{more}")
    return Known(tuple(lines), tuple(missing))
