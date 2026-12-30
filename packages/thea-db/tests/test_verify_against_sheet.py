"""verify_against_sheet compares workbook rows to database rows, value by value.

Synthetic data only: never personal data in tests.
"""

import importlib.util
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from types import ModuleType

import psycopg
import pytest

pytestmark = pytest.mark.integration

SCRIPT = Path(__file__).resolve().parents[1] / "seed" / "verify_against_sheet.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("verify_against_sheet", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


verify = _load()


@pytest.fixture
def conn(pg_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(pg_url) as c:
        c.execute("CREATE SCHEMA IF NOT EXISTS probe")
        c.execute(
            """CREATE TABLE probe.things (
                id INTEGER PRIMARY KEY, name TEXT, amount NUMERIC, active BOOLEAN,
                seen_at TIMESTAMPTZ, meta JSONB, emb VECTOR(3), tags TEXT[], ref_ids INTEGER[])"""
        )
        c.execute(
            "INSERT INTO probe.things VALUES "
            "(1, 'lamp', 12.5, TRUE, '2026-01-02 03:04:05+00', '{\"a\": 1}', '[1,2,3]',"
            " ARRAY['x', 'y; \"q\"'], '{1,2}'),"
            "(2, NULL, 3, FALSE, NULL, NULL, NULL, ARRAY['solo'], NULL)"
        )
        yield c
        c.rollback()


SHEET_ROWS = [
    {
        "id": 1,
        "name": "lamp",
        "amount": 12.5,
        "active": True,
        "seen_at": datetime(2026, 1, 2, 3, 4, 5),
        "meta": '{"a":1}',
        "emb": "[1, 2, 3]",
        "tags": 'x, y; "q"',
        "ref_ids": "1, 2",
    },
    {
        "id": 2,
        "name": "",
        "amount": 3.0,
        "active": False,
        "seen_at": None,
        "meta": None,
        "emb": None,
        "tags": "solo",
        "ref_ids": None,
    },
]


def test_matching_rows_report_no_problems(conn: psycopg.Connection) -> None:
    assert verify.compare_table(conn, "probe", "things", SHEET_ROWS) == []


def test_changed_value_is_reported_by_column_without_leaking_values(conn: psycopg.Connection) -> None:
    rows = [dict(SHEET_ROWS[0], name="desk"), SHEET_ROWS[1]]
    problems = verify.compare_table(conn, "probe", "things", rows)
    assert problems == ["probe.things id=1: column 'name' differs"]


def test_missing_and_extra_rows_are_reported(conn: psycopg.Connection) -> None:
    rows = [SHEET_ROWS[0], {"id": 3, "name": "new"}]
    problems = verify.compare_table(conn, "probe", "things", rows)
    assert "probe.things id=3: in the sheet but not in the database" in problems
    assert "probe.things id=2: in the database but not in the sheet" in problems


def test_sheet_column_missing_from_database_is_reported(conn: psycopg.Connection) -> None:
    rows = [dict(SHEET_ROWS[0], colour="red"), SHEET_ROWS[1]]
    problems = verify.compare_table(conn, "probe", "things", rows)
    assert problems == ["probe.things: sheet column 'colour' has no database column"]


def test_invalid_json_in_sheet_is_reported_not_raised(conn: psycopg.Connection) -> None:
    rows = [dict(SHEET_ROWS[0], meta='{private_key: "x"}'), SHEET_ROWS[1]]
    problems = verify.compare_table(conn, "probe", "things", rows)
    assert problems == ["probe.things id=1: column 'meta' is not valid JSON in the sheet"]
    assert "private_key" not in " ".join(problems)


def test_now_in_sheet_means_any_load_time(conn: psycopg.Connection) -> None:
    rows = [dict(SHEET_ROWS[0], seen_at="now()"), dict(SHEET_ROWS[1], seen_at="NOW()")]
    problems = verify.compare_table(conn, "probe", "things", rows)
    # row 1 has a timestamp (any value is fine); row 2's is NULL, so "now()" wasn't honoured
    assert problems == ["probe.things id=2: column 'seen_at' differs"]
