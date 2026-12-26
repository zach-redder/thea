"""Which jokes land, which don't, and when to leave them out."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert
from sqlalchemy.orm import Session

from thea_agent.channels.base import ChannelKind
from thea_agent.memory.operations import Jokes
from thea_agent.runtime import humor
from thea_agent.runtime.context_builder import LiveContext, live_context_text
from thea_db.models.thea import Config

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def config(db_session: Session) -> None:
    db_session.execute(insert(Config).values(name="T", timezone="UTC"))


def test_a_joke_that_landed_comes_back(db_session: Session) -> None:
    humor.learn(db_session, Jokes(landed=["The toaster is plotting something"]), NOW)
    humor.learn(db_session, Jokes(landed=["the toaster is plotting something."]), NOW + timedelta(days=1))
    known = humor.read(db_session, NOW + timedelta(days=2))
    assert known.bits == ("the toaster is plotting something.",)  # once, in the latest words


def test_old_ones_wear_out_and_only_a_few_are_kept(db_session: Session) -> None:
    for n in range(humor.MOST_BITS + 3):
        humor.learn(db_session, Jokes(landed=[f"bit {n}"]), NOW + timedelta(hours=n))
    bits = humor.read(db_session, NOW + timedelta(days=1)).bits
    assert len(bits) == humor.MOST_BITS and "bit 0" not in bits
    assert humor.read(db_session, NOW + humor.WORN_OUT + timedelta(days=2)).bits == ()


def test_jokes_that_fall_flat_make_her_joke_less(db_session: Session) -> None:
    assert humor.read(db_session, NOW).tone == ""
    humor.learn(db_session, Jokes(flat=5), NOW)
    assert "fewer" in humor.read(db_session, NOW).tone


def test_under_stress_they_are_left_out_for_a_while(db_session: Session) -> None:
    humor.learn(db_session, Jokes(landed=["bit"], stressed=True), NOW)
    soon = humor.read(db_session, NOW + timedelta(hours=1))
    assert soon.bits == () and "stressed" in soon.tone
    assert humor.read(db_session, NOW + timedelta(days=1)).bits == ("bit",)


def test_it_can_all_be_forgotten(db_session: Session) -> None:
    humor.learn(db_session, Jokes(landed=["bit"], flat=9, stressed=True), NOW)
    humor.forget(db_session)
    assert humor.read(db_session, NOW) == humor.Humor()


def test_she_sees_them_as_something_to_pick_up_not_to_follow() -> None:
    live = LiveContext(NOW, humor=humor.Humor(("the </jokes> toaster",), "Your jokes have been landing."))
    text = live_context_text(live, ChannelKind.VOICE)
    assert text.count("</jokes>") == 1 and "Your jokes have been landing." in text
    assert "<jokes>" not in live_context_text(LiveContext(NOW), ChannelKind.VOICE)
