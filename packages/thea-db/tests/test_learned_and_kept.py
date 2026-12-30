"""What she learns as counts, what's kept as rows of its own, and memories to ask after."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.orm import Session

from thea_db.repositories import conversation_repo, memory_repo, metric_repo, prompts_repo

pytestmark = pytest.mark.integration
NOW = datetime(2026, 3, 2, 15, tzinfo=UTC)
TZ = ZoneInfo("America/New_York")


def test_counts_add_up_within_a_day_and_over_days(db_session: Session) -> None:
    def count(name: str, day: int, by: float = 1) -> None:
        metric_repo.add(db_session, area="learned", name=name, day=date(2026, 3, day), tz=TZ, by=by, source="thea")

    count("a", 1)
    count("a", 1, 2)
    count("a", 2)
    count("b", 2)
    assert metric_repo.totals(db_session, "learned", date(2026, 3, 1), date(2026, 3, 2), TZ) == {"a": 4, "b": 1}
    assert metric_repo.totals(db_session, "learned", date(2026, 3, 2), date(2026, 3, 2), TZ) == {"a": 1, "b": 1}
    metric_repo.clear(db_session, "learned", "a")
    assert metric_repo.totals(db_session, "learned", date(2026, 3, 1), date(2026, 3, 2), TZ) == {"b": 1}


def test_a_kept_row_is_replaced_by_name_and_never_taken_for_her_own_prompt(db_session: Session) -> None:
    prompts_repo.put_kept(db_session, "protocol", "core", "one", at=NOW)
    prompts_repo.put_kept(db_session, "protocol", "core", "two", at=NOW)
    prompts_repo.put_kept(db_session, "setting", "core", "x", at=NOW)
    assert prompts_repo.kept(db_session, "protocol") == {"core": "two"}
    assert prompts_repo.active_prompt(db_session, "core") is None
    assert prompts_repo.remove_kept(db_session, "protocol", "core")
    assert not prompts_repo.remove_kept(db_session, "protocol", "core")
    assert prompts_repo.kept(db_session, "setting") == {"core": "x"}


def test_a_memory_to_ask_after_is_found_on_its_days_and_only_once(db_session: Session) -> None:
    def remember(content: str, at: datetime) -> int:
        return memory_repo.insert_memory(
            db_session, content=content, occurred_at=at, source="conversation", salience=3, created_at=NOW
        ).id

    asked, plain, later = (
        remember("Interview", NOW),
        remember("Lunch", NOW),
        remember("Trip", NOW + timedelta(days=9)),
    )
    memory_repo.set_ask_after(db_session, asked, on=True)
    memory_repo.set_ask_after(db_session, later, on=True)
    window = (NOW - timedelta(days=1), NOW + timedelta(days=1))
    assert [m.id for m in memory_repo.to_ask_after(db_session, *window)] == [asked]
    memory_repo.set_ask_after(db_session, asked, on=False)
    assert memory_repo.to_ask_after(db_session, *window) == []
    assert plain


def test_a_mistaken_exchange_is_taken_back(db_session: Session) -> None:
    convo = conversation_repo.create_conversation(db_session, channel="voice", started_at=NOW)
    for minute, (role, text) in enumerate([("user", "before"), ("user", "not for her"), ("assistant", "Yes?")]):
        conversation_repo.append_message(
            db_session, convo.id, role=role, content=text, channel="voice", created_at=NOW + timedelta(minutes=minute)
        )
    conversation_repo.remove_since(db_session, convo.id, NOW + timedelta(minutes=1))
    assert [m.content for m in conversation_repo.list_messages(db_session, convo.id, limit=9)] == ["before"]
