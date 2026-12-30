#!/usr/bin/env python3
"""Extracts populated data rows from THEA DB.xlsx into seed/local_seed.sql.

This file is gitignored on purpose (see seed/README.md) -- the sheet
contains real personal data, not fixtures. Re-run this locally whenever
you want fresh seed data; nothing here should ever be committed.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from thea_db.schema_reader import (
    Schema,
    is_array_type,
    load_registry,
    order_tables,
    read_table_rows,
    require_xlsx_path,
    split_list_cell,
    sql_type,
)

SEED_FILE = Path(__file__).parent / "local_seed.sql"


def sql_literal(value: Any) -> str:
    if value is None or value == "":
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return repr(int(value))
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, (date, datetime)):
        return f"'{value.isoformat()}'"
    text = str(value).replace("'", "''")
    return f"'{text}'"


def array_literal(value: Any, pg_type: str) -> str:
    # Workbook list cells are comma-separated ("a, b"); see schema_reader.split_list_cell.
    items = split_list_cell(value)
    if items is None:
        return "NULL"
    element_is_int = pg_type.startswith("INTEGER")
    rendered = [str(int(i)) if element_is_int else sql_literal(i) for i in items]
    return f"ARRAY[{', '.join(rendered)}]::{pg_type}"


def render_insert(
    schema_name: str, table_name: str, rows: list[dict[str, Any]], column_types: dict[str, str] | None = None
) -> str | None:
    if not rows:
        return None
    column_types = column_types or {}
    columns = [c for c in rows[0].keys() if c is not None]

    def literal(column: str, value: Any) -> str:
        pg_type = column_types.get(column, "")
        return array_literal(value, pg_type) if is_array_type(pg_type) else sql_literal(value)

    has_id = "id" in columns
    overriding = " OVERRIDING SYSTEM VALUE" if has_id else ""
    lines = [f"INSERT INTO {schema_name}.{table_name} ({', '.join(columns)}){overriding} VALUES"]
    value_rows = []
    for row in rows:
        values = ", ".join(literal(c, row.get(c)) for c in columns)
        value_rows.append(f"    ({values})")
    statement = "\n".join(lines) + "\n" + ",\n".join(value_rows) + ";"
    if has_id:
        # explicit ids via OVERRIDING SYSTEM VALUE don't advance the identity
        # sequence, so later un-overridden inserts would collide with these.
        statement += (
            f"\nSELECT setval(pg_get_serial_sequence('{schema_name}.{table_name}', 'id'), "
            f"(SELECT MAX(id) FROM {schema_name}.{table_name}));"
        )
    return statement


def generate(xlsx_path: Path, on_invalid: Callable[[str], None] | None = None) -> str:
    registry = load_registry(xlsx_path)
    header_comment = (
        "-- Generated from THEA DB.xlsx by seed/import_from_sheet.py."
        " Contains real personal data -- never commit this file."
    )
    blocks = [header_comment]
    for schema in registry.schemas:
        if schema.name == "public":
            continue
        schema_sql = render_schema_inserts(schema, lambda name: read_table_rows(xlsx_path, name), on_invalid)
        if schema_sql:
            blocks.append(schema_sql)
    return "\n\n".join(blocks) + "\n"


class InvalidCellsError(ValueError):
    """Workbook cells Postgres would reject. Names the cells, never their values (personal data)."""

    def __init__(self, cells: list[str]) -> None:
        self.cells = cells
        super().__init__(
            "Invalid JSON in THEA DB.xlsx (fix these cells, or pass --skip-invalid-json):\n  " + "\n  ".join(cells)
        )


def _checked_rows(
    schema_name: str, table_name: str, rows: list[dict[str, Any]], column_types: dict[str, str], invalid: list[str]
) -> list[dict[str, Any]]:
    """Rows with invalid JSONB cells recorded in `invalid` and blanked."""
    json_columns = [c for c, t in column_types.items() if t == "JSONB"]
    checked = []
    for row in rows:
        row = dict(row)
        for column in json_columns:
            value = row.get(column)
            if not isinstance(value, str) or value == "":
                continue
            try:
                json.loads(value)
            except json.JSONDecodeError:
                invalid.append(f"{schema_name}.{table_name} id={int(row['id'])} column={column}")
                row[column] = None
        checked.append(row)
    return checked


def render_schema_inserts(
    schema: Schema,
    rows_for: Callable[[str], list[dict[str, Any]]],
    on_invalid: Callable[[str], None] | None = None,
) -> str:
    """INSERTs for one schema. Invalid JSON raises InvalidCellsError unless `on_invalid`
    is given, in which case each bad cell is reported to it and inserted as NULL."""
    invalid: list[str] = []
    inserts = []
    # Parents first, same order as the CREATE TABLEs, or foreign keys reject child rows.
    for t in order_tables(schema.tables):
        types = {c.name: sql_type(t.name, c) for c in t.columns}
        rows = _checked_rows(schema.name, t.name, rows_for(t.name), types, invalid)
        inserts.append(render_insert(schema.name, t.name, rows, types))
    if invalid and on_invalid is None:
        raise InvalidCellsError(invalid)
    for cell in invalid:
        on_invalid(cell)  # type: ignore[misc]  # narrowed by the raise above
    return "\n\n".join(i for i in inserts if i)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xlsx", type=Path, default=None)
    parser.add_argument(
        "--skip-invalid-json",
        action="store_true",
        help="seed invalid JSON cells as NULL (with a warning) instead of failing",
    )
    args = parser.parse_args()

    def warn(cell: str) -> None:
        print(f"WARNING: invalid JSON, seeded as NULL: {cell}", file=sys.stderr)

    xlsx_path = require_xlsx_path(args.xlsx)
    try:
        content = generate(xlsx_path, warn if args.skip_invalid_json else None)
    except InvalidCellsError as err:
        raise SystemExit(str(err)) from None
    SEED_FILE.write_text(content, encoding="utf-8", newline="\n")
    print(f"wrote {SEED_FILE} ({len(content.splitlines())} lines) -- gitignored, not committed")


if __name__ == "__main__":
    main()
