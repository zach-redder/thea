"""Tool groups from thea.tools/thea.integrations, and the audit log in thea.tool_calls."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import insert, update
from sqlalchemy.orm import Session

from thea_db.models.thea import Integrations, Tools
from thea_db.repositories import conversation_repo, tool_repo

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)


def _seed(db_session: Session) -> dict[str, int]:
    cal, spotify = (
        db_session.execute(
            insert(Integrations).returning(Integrations.id),
            [
                {"name": "google_calendar", "enabled": True, "status": "not_configured"},
                {"name": "spotify", "enabled": False},
            ],
        )
        .scalars()
        .all()
    )
    rows: list[dict[str, Any]] = [
        {"name": "calendar_manage", "integration_id": cal, "enabled": True, "requires_confirm": True},
        {"name": "spotify_control", "integration_id": spotify, "enabled": True, "requires_confirm": True},
        {"name": "get_weather", "integration_id": None, "enabled": True, "requires_confirm": False},
        {"name": "amazon_order_lookup", "integration_id": None, "enabled": False},
    ]
    ids = db_session.execute(insert(Tools).returning(Tools.id), rows).scalars().all()
    return {r["name"]: i for r, i in zip(rows, ids, strict=True)}


def test_groups_reflect_both_the_tool_row_and_its_integration(db_session: Session) -> None:
    ids = _seed(db_session)
    groups = tool_repo.tool_groups(db_session)
    assert groups["calendar_manage"] == tool_repo.ToolGroup(
        ids["calendar_manage"], "calendar_manage", True, True, "google_calendar"
    )
    assert groups["spotify_control"].enabled is False  # its integration is off
    assert groups["get_weather"].enabled is True and groups["get_weather"].integration is None
    assert groups["amazon_order_lookup"].enabled is False


def test_a_group_knows_whether_its_account_is_signed_in(db_session: Session) -> None:
    _seed(db_session)
    assert tool_repo.tool_groups(db_session)["calendar_manage"].connected is False
    db_session.execute(update(Integrations).where(Integrations.name == "google_calendar").values(status="connected"))
    assert tool_repo.tool_groups(db_session)["calendar_manage"].connected is True


def test_a_call_is_logged_then_finished(db_session: Session) -> None:
    convo = conversation_repo.create_conversation(db_session, channel="web", started_at=NOW)
    call_id = tool_repo.log_call(
        db_session,
        conversation_id=convo.id,
        tool_id=_seed(db_session)["get_weather"],
        tool="get_weather",
        arguments={"place": "Boston"},
        status="pending",
        at=NOW,
    )
    tool_repo.finish_call(
        db_session, call_id, status="done", approved_by="policy", output="Snow, -2C", at=NOW + timedelta(seconds=1)
    )
    [row] = tool_repo.calls_for_conversation(db_session, convo.id)
    assert (row.tool, row.status, row.approved_by, row.output) == ("get_weather", "done", "policy", "Snow, -2C")
    assert row.arguments == {"place": "Boston"}
