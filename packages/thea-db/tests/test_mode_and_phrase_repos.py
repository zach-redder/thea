"""Her mode and its history, and the phrases that stand for a request."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from thea_db.models.thea import Config, ModeChanges
from thea_db.repositories import config_repo, conversation_repo, mode_repo, phrase_repo

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)
HOUR = timedelta(hours=1)


@pytest.fixture(autouse=True)
def config_row(db_session: Session) -> None:
    db_session.execute(insert(Config).values(name="T"))


def test_she_is_active_until_told_otherwise(db_session: Session) -> None:
    config = config_repo.get_config(db_session)
    assert config is not None and config.mode == "active"


def test_a_switch_closes_the_old_stretch_and_moves_the_privacy_flag_with_it(db_session: Session) -> None:
    assert mode_repo.switch(db_session, "private", at=NOW, by="web")
    config = config_repo.get_config(db_session)
    assert config is not None and (config.mode, config.privacy_mode) == ("private", True)
    assert mode_repo.switch(db_session, "asleep", at=NOW + HOUR, by="voice")
    config = config_repo.get_config(db_session)
    assert config is not None and (config.mode, config.privacy_mode) == ("asleep", False)
    rows = db_session.execute(
        select(ModeChanges.mode, ModeChanges.started_at, ModeChanges.ended_at).order_by(ModeChanges.id)
    ).all()
    assert [tuple(r) for r in rows] == [("private", NOW, NOW + HOUR), ("asleep", NOW + HOUR, None)]


def test_switching_to_the_same_mode_changes_nothing(db_session: Session) -> None:
    mode_repo.switch(db_session, "asleep", at=NOW, by="web")
    assert not mode_repo.switch(db_session, "asleep", at=NOW + HOUR, by="web")
    assert mode_repo.since(db_session) == NOW


def test_privacy_set_by_hand_in_the_table_still_counts(db_session: Session) -> None:
    db_session.execute(update(Config).values(privacy_mode=True))
    config = config_repo.get_config(db_session)
    assert config is not None and config.mode == "private"


def test_an_unknown_mode_is_refused(db_session: Session) -> None:
    with pytest.raises(ValueError):
        mode_repo.switch(db_session, "party", at=NOW, by="web")


@pytest.mark.parametrize(
    ("begin", "end", "touched"),
    [(-2, -1, False), (-1, 1, True), (1, 2, True), (3, 5, True), (4, 5, False), (-5, 9, True)],
)
def test_whether_a_day_overlaps_a_stretch_she_was_not_to_remember(
    db_session: Session, begin: int, end: int, touched: bool
) -> None:
    mode_repo.switch(db_session, "private", at=NOW, by="web")
    mode_repo.switch(db_session, "active", at=NOW + 4 * HOUR, by="web")
    assert mode_repo.unremembered_between(db_session, NOW + begin * HOUR, NOW + end * HOUR) is touched


def test_a_stretch_still_running_overlaps_everything_after_it(db_session: Session) -> None:
    mode_repo.switch(db_session, "off", at=NOW, by="web")
    assert mode_repo.unremembered_between(db_session, NOW + 5 * HOUR, NOW + 6 * HOUR)
    assert not mode_repo.unremembered_between(db_session, NOW - 5 * HOUR, NOW)


def test_private_and_ordinary_talk_are_separate_conversations(db_session: Session) -> None:
    open_one = conversation_repo.create_conversation(db_session, channel="web", started_at=NOW)
    idle = timedelta(hours=2)
    found = conversation_repo.latest_active_conversation(db_session, now=NOW, idle=idle, private=False)
    assert found is not None and found.id == open_one.id
    assert conversation_repo.latest_active_conversation(db_session, now=NOW, idle=idle, private=True) is None
    conversation_repo.mark_private(db_session, open_one.id)
    assert conversation_repo.latest_active_conversation(db_session, now=NOW, idle=idle, private=False) is None


def test_a_phrase_counts_only_as_the_whole_sentence(db_session: Session) -> None:
    phrase_repo.add(db_session, "Movie time", "dim the lights to 20%", at=NOW)
    assert phrase_repo.request_for(db_session, "movie time!") == "dim the lights to 20%"
    assert phrase_repo.request_for(db_session, " Movie,  TIME ") == "dim the lights to 20%"
    assert phrase_repo.request_for(db_session, "is it movie time") is None
    assert phrase_repo.request_for(db_session, "") is None


def test_the_same_phrase_replaces_the_old_meaning(db_session: Session) -> None:
    phrase_repo.add(db_session, "Movie time", "one", at=NOW)
    phrase_repo.add(db_session, "movie time.", "two", at=NOW)
    assert [(p.phrase, p.request) for p in phrase_repo.all_phrases(db_session)] == [("movie time.", "two")]


def test_one_phrase_at_a_time_is_on_the_button(db_session: Session) -> None:
    first = phrase_repo.add(db_session, "Movie time", "one", at=NOW, on_button=True)
    second = phrase_repo.add(db_session, "Heading out", "two", at=NOW, on_button=True)
    assert [p.id for p in phrase_repo.all_phrases(db_session) if p.on_button] == [second.id]
    on = phrase_repo.on_button(db_session)
    assert on is not None and on.request == "two"
    assert phrase_repo.remove(db_session, second.id) and not phrase_repo.remove(db_session, second.id)
    assert phrase_repo.on_button(db_session) is None and first.id


@pytest.mark.parametrize("bad", ["", "  ", "...", "x" * 81])
def test_a_phrase_needs_words_and_an_end(db_session: Session, bad: str) -> None:
    with pytest.raises(ValueError):
        phrase_repo.add(db_session, bad, "one", at=NOW)
