"""What the phone last said about itself: merged field by field, gone when stale."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.runtime.loop import TurnRunner
from thea_agent.runtime.phone import phone_lines
from thea_contracts import PhoneContext
from thea_db.models.thea import Config
from thea_db.phone_store import PhoneStore
from thea_db.session_store import SessionStore

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 24, 17, tzinfo=UTC)


async def push(store: PhoneStore, minutes_ago: int, **fields: Any) -> None:
    context = PhoneContext(**fields)
    sent = context.model_dump(include=context.model_fields_set - {"kind", "source"})
    await store.update(sent, at=NOW - timedelta(minutes=minutes_ago))


async def test_each_push_changes_only_what_it_mentions(redis_url: str, redis_client: Any) -> None:
    store = PhoneStore(AsyncRedis.from_url(redis_url, decode_responses=True))
    assert phone_lines(await store.read(), NOW) == []
    await push(store, 50, place="gym", movement="arriving")
    await push(store, 5, battery_percent=9, charging=False)
    await push(store, 2, focus_mode="work")
    assert phone_lines(await store.read(), NOW) == [
        "Phone: at gym (since 50 min ago)",
        "Phone: focus mode work",
        "Phone: battery 9%",
    ]


async def test_null_clears_and_old_news_goes_quiet(redis_url: str, redis_client: Any) -> None:
    store = PhoneStore(AsyncRedis.from_url(redis_url, decode_responses=True))
    await push(store, 60 * 13, focus_mode="sleep")
    await push(store, 40, movement="driving", now_playing="A song")
    await push(store, 30, battery_percent=9, charging=True)
    await push(store, 20, place="home")
    await push(store, 1, place=None)
    assert phone_lines(await store.read(), NOW) == []  # charging, between places, and the rest is stale
    await push(store, 3, place="home", movement="leaving", now_playing="A <b>song</b>")
    assert phone_lines(await store.read(), NOW) == [
        "Phone: just left home",
        "Phone: playing something",
    ]  # never the title: whoever uploads it picks the words


async def test_clear_forgets_everything(redis_url: str, redis_client: Any) -> None:
    store = PhoneStore(AsyncRedis.from_url(redis_url, decode_responses=True))
    await push(store, 1, place="home")
    await store.clear()
    assert await store.read() == {}


async def test_she_sees_it_fenced_and_not_in_privacy_mode(
    redis_url: str,
    redis_client: Any,
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    fake_llm: Callable[..., Any],
) -> None:
    db_session.execute(insert(Config).values(default_model="big", fast_model="small", timezone="UTC"))
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    phone, llm = PhoneStore(redis), fake_llm(["Hey.", "Hey."])
    await push(phone, 5, place="gym")
    runner = TurnRunner(
        session_factory=db_session_factory, store=SessionStore(redis), llm=llm, clock=lambda: NOW, phone=phone
    )

    async def ask() -> str:
        async for _ in runner.run("hi", channel=ChannelKind.PHONE):
            pass
        text: str = llm.calls[-1][0].system[1]["text"]
        return text

    assert "<accounts>\n- Phone: at gym (since 5 min ago)\n</accounts>" in await ask()
    db_session.execute(update(Config).values(privacy_mode=True))
    assert "gym" not in await ask()


def test_free_text_from_the_phone_is_short() -> None:
    for field in ("place", "focus_mode", "now_playing"):
        with pytest.raises(ValidationError):
            PhoneContext.model_validate({field: "x" * 201})
