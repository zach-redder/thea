"""Connectors joined to the app: which links may be opened, which accounts count as connected, the syncs."""

from datetime import UTC, datetime
from typing import Any

import pytest
from connector_fakes import FakeService
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import insert, update

from thea_agent.core.config import Settings
from thea_agent.integrations.keys import ConnectorKeys
from thea_agent.integrations.platforms import PlatformSync, Vercel
from thea_agent.integrations.web import SessionLinks
from thea_agent.runtime.loop import AWARENESS_GROUPS
from thea_agent.tools.catalog import build_registry
from thea_db.awareness_store import AwarenessStore
from thea_db.link_store import LinkStore
from thea_db.models.thea import Integrations, Tools
from thea_db.session_store import SessionStore, Turn

NOW = datetime(2026, 12, 24, 17, tzinfo=UTC)


@pytest.mark.integration
async def test_only_searched_pages_and_links_zach_typed_may_be_opened(redis_url: str, redis_client: Any) -> None:
    redis = Redis.from_url(redis_url, decode_responses=True)
    turns = SessionStore(redis)
    links = SessionLinks(LinkStore(redis), turns)
    await turns.append_turn(1, Turn("user", "Read https://a.example/x?y=1, then (b.example/z)."))
    await turns.append_turn(1, Turn("assistant", "I also like https://mine.example/"))
    await links.add(1, ["https://found.example/"])

    for url in ("https://a.example/x?y=1", "https://b.example/z", "http://b.example/z", "https://found.example/"):
        assert await links.allowed(1, url), url
    for url in ("https://a.example/x?y=12", "https://a.example/", "https://mine.example/"):
        assert not await links.allowed(1, url), url
    assert not await links.allowed(2, "https://found.example/")  # another conversation
    await redis.aclose()


@pytest.mark.integration
async def test_platform_news_is_published_only_while_switched_on(
    db_session: Any, db_session_factory: Any, redis_url: str, redis_client: Any
) -> None:
    iid = db_session.execute(
        insert(Integrations).values(name="vercel", enabled=True).returning(Integrations.id)
    ).scalar_one()
    db_session.execute(insert(Tools).values(name="vercel_status", enabled=True, integration_id=iid))
    redis = Redis.from_url(redis_url, decode_responses=True)
    store = AwarenessStore(redis)
    failed = {"name": "site", "state": "ERROR", "createdAt": 1, "target": "production"}
    fake = FakeService({"GET /v7/deployments": {"deployments": [failed]}})
    sync = PlatformSync(Vercel("t", fake.http), store, db_session_factory)

    await sync.run(NOW)
    assert [a.source for a in await store.current()] == ["vercel"]
    db_session.execute(update(Integrations).values(enabled=False))
    await sync.run(NOW)
    assert await store.current() == [] and len(fake.seen) == 1
    await redis.aclose()


def test_every_platform_news_source_has_a_switch() -> None:
    assert {AWARENESS_GROUPS[p] for p in ("vercel", "render", "supabase")} == {
        "vercel_status",
        "render_status",
        "supabase_status",
    }


def test_keys_decide_what_is_connected_and_never_print() -> None:
    keys = ConnectorKeys(brave="sekrit", steam="sekrit")
    assert keys.connected() == {"brave_search"}  # Steam also needs his id
    assert "sekrit" not in repr(keys)
    settings = Settings(vercel_token=SecretStr("a"), steam_api_key=SecretStr("b"), steam_id="7", render_api_key=None)
    connected = settings.connector_keys().connected()
    assert {"vercel", "steam"} <= connected and "render" not in connected


def test_a_garmin_key_connects_the_watch() -> None:
    keys = Settings(garmin_api_key=SecretStr("sekrit")).connector_keys()
    assert "garmin" in keys.connected() and "sekrit" not in repr(keys)
    names = {s.name for s in build_registry(keys=keys).all() if s.is_available()}
    assert {"workouts", "watch_health"} <= names


def test_unconfigured_connectors_are_never_offered() -> None:
    names = {s.name for s in build_registry().all() if s.is_available()}
    assert "web_search" not in names and "get_directions" not in names and "discord_send" not in names
    assert "read_web_page" in names


def test_the_home_needs_both_an_address_and_a_token() -> None:
    assert ConnectorKeys(home_assistant="sekrit").connected() == frozenset()
    keys = ConnectorKeys(home_assistant="sekrit", home_assistant_url="http://ha.local:8123")
    assert keys.connected() == {"home_assistant"}
    names = {s.name for s in build_registry(keys=keys).all() if s.is_available()}
    assert {"home_devices", "home_control", "home_secure"} <= names


def test_every_sign_in_has_tools_behind_it() -> None:
    connected = {s.group for s in build_registry().all() if s.needs_connection}
    assert connected == {
        "calendar_manage",
        "email_search_and_draft",
        "drive_manage",
        "contacts_lookup",
        "youtube_channel",
        "outlook_manage",
        "spotify_control",
        "twitch_live",
        "get_financial_summary",
    }
