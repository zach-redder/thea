#!/usr/bin/env python3
"""Checks that the database holds exactly the data in THEA DB.xlsx, value by value.

For every workbook table (except the public registry sheets) and every row, each
column is compared in Postgres as `db_value IS NOT DISTINCT FROM CAST(sheet_value AS
column_type)`. So dates, numerics, JSONB and vectors are compared as their real
types, not as strings. Rows are matched by `id`.

Prints only table names, ids and column names, never values, because the
workbook holds personal data. Exit code 1 if anything differs.

    uv run python packages/thea-db/seed/verify_against_sheet.py      # or: just seed-verify
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from thea_db.schema_reader import split_list_cell

DEFAULT_DATABASE_URL = "postgresql://thea:thea@localhost:5433/thea"


def as_text(value: Any) -> str | None:
    """The value as Postgres input text. Mirrors import_from_sheet.sql_literal."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    return str(value)


_LOAD_TIME_VALUES = frozenset({"now()", "now", "current_timestamp"})


def _is_load_time(value: Any) -> bool:
    return isinstance(value, str) and value.strip().lower() in _LOAD_TIME_VALUES


def _is_json(value: Any) -> bool:
    if not isinstance(value, str) or value == "":
        return True
    try:
        json.loads(value)
    except json.JSONDecodeError:
        return False
    return True


def _param(value: Any, pg_type: str) -> Any:
    # Array columns hold comma-separated list cells; psycopg sends a list as text[] and
    # Postgres casts it to the column's array type (e.g. integer[]).
    return split_list_cell(value) if pg_type.endswith("[]") else as_text(value)


def _column_types(conn: psycopg.Connection, schema: str, table: str) -> dict[str, str]:
    rows = conn.execute(
        """SELECT a.attname, format_type(a.atttypid, a.atttypmod)
             FROM pg_attribute a
            WHERE a.attrelid = to_regclass(%s) AND a.attnum > 0 AND NOT a.attisdropped""",
        (f"{schema}.{table}",),
    ).fetchall()
    return {name: type_ for name, type_ in rows}


def compare_table(conn: psycopg.Connection, schema: str, table: str, sheet_rows: list[dict[str, Any]]) -> list[str]:
    where = f"{schema}.{table}"
    types = _column_types(conn, schema, table)
    if not types:
        return [f"{where}: table missing from the database"]

    sheet_columns = [c for c in (sheet_rows[0].keys() if sheet_rows else []) if c is not None]
    unknown = [c for c in sheet_columns if c not in types]
    if unknown:
        return [f"{where}: sheet column '{c}' has no database column" for c in unknown]

    conn.execute("SET TIME ZONE 'UTC'")  # naive workbook datetimes are UTC (docs/conventions.md)
    problems: list[str] = []
    table_ident = sql.Identifier(schema, table)
    db_ids = {r[0] for r in conn.execute(sql.SQL("SELECT id FROM {}").format(table_ident)).fetchall()}

    sheet_ids: set[int] = set()
    for row in sheet_rows:
        row_id = int(row["id"])
        sheet_ids.add(row_id)
        if row_id not in db_ids:
            problems.append(f"{where} id={row_id}: in the sheet but not in the database")
            continue
        # Cells Postgres can't even parse are reported up front: letting the CAST fail
        # would abort the check, and Postgres error messages quote the (personal) value.
        bad_json = [c for c in sheet_columns if types[c] in ("json", "jsonb") and not _is_json(row.get(c))]
        problems.extend(f"{where} id={row_id}: column '{c}' is not valid JSON in the sheet" for c in bad_json)
        columns = [c for c in sheet_columns if c not in bad_json]
        if not columns:
            continue
        checks: list[sql.Composable] = []
        params: list[Any] = []
        for c in columns:
            if _is_load_time(row.get(c)):
                # The sheet says "now()": any timestamp set at load time is correct.
                checks.append(sql.SQL("{} IS NOT NULL").format(sql.Identifier(c)))
            else:
                checks.append(
                    sql.SQL("{} IS NOT DISTINCT FROM CAST(%s AS {})").format(sql.Identifier(c), sql.SQL(types[c]))
                )
                params.append(_param(row.get(c), types[c]))
        query = sql.SQL("SELECT {} FROM {} WHERE id = %s").format(sql.SQL(", ").join(checks), table_ident)
        params.append(row_id)
        result = conn.execute(query, params).fetchone()
        assert result is not None
        problems.extend(
            f"{where} id={row_id}: column '{c}' differs" for c, same in zip(columns, result, strict=True) if not same
        )

    problems.extend(f"{where} id={i}: in the database but not in the sheet" for i in sorted(db_ids - sheet_ids))
    return problems


def main() -> None:
    from thea_db.schema_reader import load_registry, read_table_rows, require_xlsx_path

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--xlsx", type=Path, default=None)
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL))
    args = parser.parse_args()

    xlsx_path = require_xlsx_path(args.xlsx)
    registry = load_registry(xlsx_path)
    all_problems: list[str] = []
    with psycopg.connect(args.database_url) as conn:
        for schema in registry.schemas:
            if schema.name == "public":
                continue
            for table in schema.tables:
                rows = read_table_rows(xlsx_path, table.name)
                problems = compare_table(conn, schema.name, table.name, rows)
                status = "OK" if not problems else f"{len(problems)} PROBLEM(S)"
                print(f"{schema.name}.{table.name}: {len(rows)} sheet rows ... {status}")
                all_problems.extend(problems)

    if all_problems:
        print("\nDifferences:")
        for p in all_problems:
            print(f"  - {p}")
        sys.exit(1)
    print("\nDatabase matches THEA DB.xlsx.")


if __name__ == "__main__":
    main()
