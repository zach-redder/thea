from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

TYPE_MAP = {
    "int": "INTEGER",
    "text": "TEXT",
    "bool": "BOOLEAN",
    "timestamp": "TIMESTAMPTZ",
    "date": "DATE",
    "time": "TIME",
    "numeric": "NUMERIC",
    "jsonb": "JSONB",
}

# Sheet-side type bugs documented in docs/data-model.md "Known schema issues".
# Fix the sheet, then remove these.
TYPE_OVERRIDES: dict[tuple[str, str], str] = {
    ("config", "name"): "TEXT",
    ("config", "temperature"): "NUMERIC",
    ("config", "do_not_disturb_start"): "TIME",
    ("config", "do_not_disturb_end"): "TIME",
}

NN_SUFFIX_RE = re.compile(r"\s*:\s*\(NN\)\s*$", re.IGNORECASE)
REFERENCES_RE = re.compile(r"references\s+(\w+)\.(\w+)\.(\w+)", re.IGNORECASE)


@dataclass
class Column:
    id: int
    table_id: int
    name: str
    raw_type: str
    description: str
    nullable: bool
    example_value: str | None = None


@dataclass
class Table:
    id: int
    schema_id: int
    name: str
    description: str
    schema: Schema
    columns: list[Column] = field(default_factory=list)


@dataclass
class Schema:
    id: int
    name: str
    description: str
    tables: list[Table] = field(default_factory=list)


@dataclass
class Registry:
    schemas: list[Schema]

    def schema(self, name: str) -> Schema:
        return next(s for s in self.schemas if s.name == name)


def _data_rows(ws: Any) -> Iterator[tuple[Any, ...]]:
    for row in ws.iter_rows(values_only=True):
        if not row or row[0] in (None, ""):
            continue
        if not isinstance(row[0], (int, float)):
            continue
        yield row


def load_registry(xlsx_path: Path) -> Registry:
    wb = load_workbook(xlsx_path, data_only=True, read_only=True)

    schemas: dict[int, Schema] = {}
    for row in _data_rows(wb["schema_registry"]):
        sid = int(row[0])
        schemas[sid] = Schema(id=sid, name=str(row[1]).strip(), description=(row[2] or "").strip())

    tables: dict[int, Table] = {}
    for row in _data_rows(wb["table_registry"]):
        tid = int(row[0])
        schema_id = int(row[1])
        table = Table(
            id=tid,
            schema_id=schema_id,
            name=str(row[2]).strip(),
            description=(row[3] or "").strip(),
            schema=schemas[schema_id],
        )
        tables[tid] = table
        schemas[schema_id].tables.append(table)

    for row in _data_rows(wb["column_registry"]):
        table_id = int(row[1])
        nullable = bool(row[6])
        column = Column(
            id=int(row[0]),
            table_id=table_id,
            name=str(row[2]).strip(),
            raw_type=str(row[3]).strip(),
            description=(row[4] or "").strip(),
            example_value=row[5],
            nullable=nullable,
        )
        tables[table_id].columns.append(column)

    for table in tables.values():
        table.columns.sort(key=lambda c: c.id)

    return Registry(schemas=sorted(schemas.values(), key=lambda s: s.id))


def sql_type(table_name: str, column: Column) -> str:
    override = TYPE_OVERRIDES.get((table_name, column.name))
    if override:
        return override
    raw = NN_SUFFIX_RE.sub("", column.raw_type).strip().lower()
    is_array = raw.endswith("[]")
    base = raw[:-2] if is_array else raw
    pg_type = base.upper() if base.startswith("vector(") else TYPE_MAP.get(base, base.upper())
    return f"{pg_type}[]" if is_array else pg_type


def is_array_type(pg_type: str) -> bool:
    return pg_type.endswith("[]")


_ARRAY_WRAPPER_RE = re.compile(r"^\s*(?:ARRAY\s*\[(?P<sql>.*)\]|\{(?P<pg>.*)\})\s*$", re.IGNORECASE | re.DOTALL)


def split_list_cell(value: Any) -> list[str] | None:
    """A workbook list cell for a text[]/int[] column, as items.

    The sheet writes lists either as plain comma-separated text (`a, b`) or in
    SQL array syntax (`ARRAY['a, b', 'c']`, `{x,y}`), where quoted items may
    contain commas and `''` is an escaped quote.
    """
    if value is None or value == "":
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value)
    match = _ARRAY_WRAPPER_RE.match(text)
    if match:
        text = match.group("sql") if match.group("sql") is not None else match.group("pg")
    items = [i.strip() if not quoted else i for i, quoted in _split_quoted(text)]
    return [i for i in items if i] or None


def _split_quoted(text: str) -> list[tuple[str, bool]]:
    """Split on commas outside '...' or "..." quotes; returns (item, was_quoted)."""
    items: list[tuple[str, bool]] = []
    buf: list[str] = []
    quote: str | None = None
    quoted = False
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote and text[i + 1 : i + 2] == quote:  # doubled quote = literal quote
                buf.append(ch)
                i += 1
            elif ch == quote:
                quote = None
            else:
                buf.append(ch)
        elif ch in "'\"" and not "".join(buf).strip():
            quote, quoted = ch, True
            buf = []
        elif ch == ",":
            items.append(("".join(buf), quoted))
            buf, quoted = [], False
        elif not (quoted and ch.isspace()):
            buf.append(ch)
        i += 1
    items.append(("".join(buf), quoted))
    return items


def order_tables(tables: list[Table]) -> list[Table]:
    """Parents before children (by `references schema.table.id` markers), else sheet order.

    Used for both CREATE TABLE order (migrations) and INSERT order (seed), so
    foreign keys are satisfied in each.
    """
    by_name = {t.name: t for t in tables}
    deps: dict[str, set[str]] = {t.name: set() for t in tables}
    for t in tables:
        for c in t.columns:
            match = REFERENCES_RE.search(c.description or "")
            if match and match.group(2) in by_name and match.group(2) != t.name:
                deps[t.name].add(match.group(2))

    ordered: list[Table] = []
    seen: set[str] = set()

    def visit(t: Table) -> None:
        if t.name in seen:
            return
        seen.add(t.name)
        for dep_name in sorted(deps[t.name]):
            visit(by_name[dep_name])
        ordered.append(t)

    for t in tables:
        visit(t)
    return ordered


def read_table_rows(xlsx_path: Path, sheet_name: str) -> list[dict[str, Any]]:
    wb = load_workbook(xlsx_path, data_only=True, read_only=True)
    if sheet_name not in wb.sheetnames:
        return []  # runtime tables are defined in the registry only, with no data sheet
    ws = wb[sheet_name]
    rows = list(ws.iter_rows(values_only=True))
    header = [h.strip() if isinstance(h, str) else h for h in rows[2]]
    data_rows = []
    for row in rows[4:]:
        if not row or row[0] in (None, "", "PK"):
            continue
        if not isinstance(row[0], (int, float)):
            continue
        record = dict(zip(header, row, strict=False))
        if is_placeholder_row(record):
            continue
        data_rows.append(record)
    return data_rows


_BOOKKEEPING_COLUMNS = frozenset({"id", "created_at", "updated_at"})


def is_placeholder_row(row: dict[Any, Any]) -> bool:
    """A template row with only an id (and maybe timestamps) filled in. It isn't data,
    so it's neither seeded nor expected in the database."""
    return all(v in (None, "") for k, v in row.items() if k is not None and k not in _BOOKKEEPING_COLUMNS)


def default_xlsx_path() -> Path:
    import os

    env_path = os.environ.get("THEA_SCHEMA_XLSX")
    if env_path:
        return Path(env_path)
    # packages/thea-db/src/thea_db/schema_reader.py -> parents[5] is the folder that holds thea/
    return Path(__file__).resolve().parents[5] / "THEA DB.xlsx"


def require_xlsx_path(cli_arg: Path | None) -> Path:
    xlsx_path = cli_arg or default_xlsx_path()
    if not xlsx_path.exists():
        raise SystemExit(
            f"Schema source not found: {xlsx_path}\nSet --xlsx or THEA_SCHEMA_XLSX to THEA DB.xlsx's location."
        )
    return xlsx_path
