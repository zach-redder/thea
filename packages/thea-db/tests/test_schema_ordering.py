"""Tables must be created and seeded parents-first, or foreign keys reject the rows."""

import importlib.util
from pathlib import Path
from types import ModuleType

from thea_db.schema_reader import Column, Schema, Table, order_tables

SEED_SCRIPT = Path(__file__).resolve().parents[1] / "seed" / "import_from_sheet.py"


def _load_seed_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("import_from_sheet", SEED_SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _schema_with_child_listed_first() -> Schema:
    schema = Schema(id=1, name="thea", description="")
    child = Table(id=1, schema_id=1, name="tools", description="", schema=schema)
    child.columns = [
        Column(id=1, table_id=1, name="id", raw_type="int", description="PK", nullable=False),
        Column(
            id=2,
            table_id=1,
            name="integration_id",
            raw_type="int",
            description="owner (references thea.integrations.id)",
            nullable=True,
        ),
    ]
    parent = Table(id=2, schema_id=1, name="integrations", description="", schema=schema)
    parent.columns = [Column(id=3, table_id=2, name="id", raw_type="int", description="PK", nullable=False)]
    schema.tables = [child, parent]
    return schema


def test_order_tables_puts_referenced_tables_first() -> None:
    schema = _schema_with_child_listed_first()
    assert [t.name for t in order_tables(schema.tables)] == ["integrations", "tools"]


def test_order_tables_keeps_sheet_order_when_independent() -> None:
    schema = Schema(id=1, name="s", description="")
    schema.tables = [Table(id=i, schema_id=1, name=n, description="", schema=schema) for i, n in enumerate("cab")]
    assert [t.name for t in order_tables(schema.tables)] == ["c", "a", "b"]


def test_seed_inserts_parents_before_children() -> None:
    seed = _load_seed_module()
    schema = _schema_with_child_listed_first()
    rows = {"tools": [{"id": 1, "integration_id": 1}], "integrations": [{"id": 1}]}

    sql = seed.render_schema_inserts(schema, lambda table_name: rows[table_name])

    assert sql.index("INSERT INTO thea.integrations") < sql.index("INSERT INTO thea.tools")


def test_split_list_cell_handles_the_workbook_list_convention() -> None:
    from thea_db.schema_reader import split_list_cell

    assert split_list_cell("calendar.read, calendar.write") == ["calendar.read", "calendar.write"]
    assert split_list_cell("solo") == ["solo"]
    assert split_list_cell(3.0) == ["3"]
    assert split_list_cell(" a ,, b ,") == ["a", "b"]
    assert split_list_cell("") is None
    assert split_list_cell(None) is None


def test_split_list_cell_understands_sql_array_syntax() -> None:
    from thea_db.schema_reader import split_list_cell

    assert split_list_cell("ARRAY['a', 'b']") == ["a", "b"]
    assert split_list_cell("array['comma, inside', 'it''s']") == ["comma, inside", "it's"]
    assert split_list_cell('ARRAY["dq", bare ]') == ["dq", "bare"]
    assert split_list_cell("ARRAY[2, 3]") == ["2", "3"]
    assert split_list_cell("{x,y}") == ["x", "y"]
    assert split_list_cell("ARRAY[]") is None


def test_seed_renders_array_columns_as_arrays() -> None:
    seed = _load_seed_module()
    schema = Schema(id=1, name="s", description="")
    table = Table(id=1, schema_id=1, name="t", description="", schema=schema)
    table.columns = [
        Column(id=1, table_id=1, name="id", raw_type="int", description="PK", nullable=False),
        Column(id=2, table_id=1, name="tags", raw_type="text[]", description="", nullable=True),
        Column(id=3, table_id=1, name="ref_ids", raw_type="int[] : (NN)", description="", nullable=False),
    ]
    schema.tables = [table]

    sql = seed.render_schema_inserts(schema, lambda _: [{"id": 1, "tags": "a, it's b", "ref_ids": "1, 2"}])

    assert "ARRAY['a', 'it''s b']::TEXT[]" in sql
    assert "ARRAY[1, 2]::INTEGER[]" in sql


def test_read_table_rows_skips_placeholder_rows(tmp_path: Path) -> None:
    from openpyxl import Workbook

    from thea_db.schema_reader import read_table_rows

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "goals"
    ws.append(["goals"])  # title row
    ws.append(["description"])
    ws.append(["id", "goal", "created_at"])  # header (row 3)
    ws.append(["PK", "text", "timestamp"])  # type row
    ws.append([1, None, "2026-01-01"])  # placeholder: only id + timestamp
    ws.append([2, "Ship THEA", None])  # real
    ws.append([3, "", None])  # placeholder
    path = tmp_path / "book.xlsx"
    wb.save(path)

    assert read_table_rows(path, "goals") == [{"id": 2, "goal": "Ship THEA", "created_at": None}]


def _jsonb_schema() -> Schema:
    schema = Schema(id=1, name="wardrobe", description="")
    table = Table(id=1, schema_id=1, name="accessories", description="", schema=schema)
    table.columns = [
        Column(id=1, table_id=1, name="id", raw_type="int", description="PK", nullable=False),
        Column(id=2, table_id=1, name="specs", raw_type="jsonb", description="", nullable=True),
    ]
    schema.tables = [table]
    return schema


def test_seed_rejects_invalid_json_naming_the_cell_not_the_value() -> None:
    seed = _load_seed_module()
    rows = [{"id": 1, "specs": '{"ok": 1}'}, {"id": 2, "specs": '{secret_key: "x"}'}]

    try:
        seed.render_schema_inserts(_jsonb_schema(), lambda _: rows)
    except seed.InvalidCellsError as err:
        assert err.cells == ["wardrobe.accessories id=2 column=specs"]
        assert "secret_key" not in str(err)
    else:
        raise AssertionError("invalid JSON was accepted")


def test_seed_can_skip_invalid_json_cells() -> None:
    seed = _load_seed_module()
    rows = [{"id": 2, "specs": "{bad: 1}"}]
    skipped: list[str] = []

    sql = seed.render_schema_inserts(_jsonb_schema(), lambda _: rows, on_invalid=skipped.append)

    assert "(2, NULL)" in sql
    assert skipped == ["wardrobe.accessories id=2 column=specs"]


def test_read_table_rows_treats_a_missing_sheet_as_no_rows(tmp_path: Path) -> None:
    # Runtime tables (conversations, messages, ...) are registry rows only; no data sheet needed.
    from openpyxl import Workbook

    from thea_db.schema_reader import read_table_rows

    path = tmp_path / "book.xlsx"
    Workbook().save(path)
    assert read_table_rows(path, "messages") == []
