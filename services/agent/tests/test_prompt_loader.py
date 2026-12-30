"""prompt_loader reads the prompt layers from the database, preferring an active `core` row."""

import pytest
from sqlalchemy import insert
from sqlalchemy.orm import Session

from thea_agent.runtime.prompt_loader import load_core_fallback, load_layers
from thea_db.models.identity import Profile
from thea_db.models.thea import Prompts

pytestmark = pytest.mark.integration


def test_without_a_core_row_the_shipped_persona_is_used(db_session: Session) -> None:
    db_session.execute(insert(Prompts).values(name="system_base", context="global", prompt="Base.", active=True))
    db_session.execute(insert(Prompts).values(name="wardrobe_mode", context="wardrobe", prompt="Clothes.", active=True))

    layers = load_layers(db_session)

    assert layers.core == load_core_fallback()
    assert layers.situational == ["Base."]  # global prompts only, not other contexts


def test_an_active_core_row_overrides_the_file_and_is_not_repeated(db_session: Session) -> None:
    db_session.execute(insert(Prompts).values(name="core", context="global", prompt="Tuned persona.", active=True))
    db_session.execute(insert(Profile).values(name="Sam Example"))

    layers = load_layers(db_session)

    assert layers.core == "Tuned persona."
    assert layers.situational == []
    assert "Sam Example" in layers.profile_block


def test_situational_contexts_can_be_added(db_session: Session) -> None:
    db_session.execute(insert(Prompts).values(name="g", context="global", prompt="G.", active=True))
    db_session.execute(insert(Prompts).values(name="m", context="morning_brief", prompt="M.", active=True))
    assert load_layers(db_session, contexts=("morning_brief",)).situational == ["G.", "M."]
