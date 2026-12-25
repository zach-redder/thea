"""Spotify, Twitch, Home Assistant and Plaid. Synthetic devices and money."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from connector_fakes import CTX, FakeService, Tokens, by_name
from cryptography.fernet import Fernet
from redis.asyncio import Redis
from sqlalchemy import insert

from thea_agent.integrations.credentials import CredentialVault
from thea_agent.integrations.home_assistant import HomeAssistant, home_tools
from thea_agent.integrations.oauth import SignInError
from thea_agent.integrations.plaid import PlaidAccounts, finance_tool
from thea_agent.integrations.spotify import spotify_tools
from thea_agent.integrations.twitch import twitch_tool
from thea_agent.tools.registry import ToolContext, ToolFailure
from thea_db.models.thea import Integrations
from thea_db.oauth_state_store import OAuthStateStore
from thea_db.repositories.tool_repo import ToolGroup

RELAXED = ToolGroup(1, "x", True, False, None)

TRACK = {"name": "Blue", "uri": "spotify:track:1", "artists": [{"name": "Ana"}]}


async def test_spotify_plays_what_he_asked_for() -> None:
    fake = FakeService(
        {
            "GET /v1/search": {"tracks": {"items": [TRACK]}, "albums": {"items": [None]}},
            "PUT /v1/me/player/play": "",
            "GET /v1/me/player": {"is_playing": True, "item": TRACK, "device": {"name": "Desk"}},
        }
    )
    tools = by_name(spotify_tools(Tokens(), fake.http))
    assert "Blue by Ana" in await tools["spotify_play"].handler({"query": "blue", "kind": "track"}, CTX)
    assert json.loads(fake.seen[-1].content) == {"uris": ["spotify:track:1"]}
    assert "Playing Blue by Ana on Desk" in await tools["spotify_now"].handler({}, CTX)
    with pytest.raises(ToolFailure, match="couldn't find"):
        await tools["spotify_play"].handler({"query": "x", "kind": "album"}, CTX)


async def test_spotify_control_is_reversible_and_explains_a_missing_device() -> None:
    fake = FakeService({"POST /v1/me/player/next": "", "PUT /v1/me/player/volume": ""})
    control = by_name(spotify_tools(Tokens(), fake.http))["spotify_control"]
    assert control.requires_confirm(None) and not control.requires_confirm(RELAXED)
    await control.handler({"action": "next"}, CTX)
    await control.handler({"action": "volume", "volume": 30}, CTX)
    assert fake.seen[-1].url.params["volume_percent"] == "30"
    with pytest.raises(ToolFailure, match="Nothing is playing"):  # Spotify answers 404 with no active device
        await control.handler({"action": "pause"}, CTX)


PC = {"id": "pc", "name": "Desk PC", "type": "Computer", "is_active": False, "is_restricted": False}
PHONE = {"id": "phone", "name": "Phone", "type": "Smartphone", "is_active": False, "is_restricted": False}


class Player:
    """Spotify as it really answers: no active device is a 404, and a command that worked has an odd body."""

    def __init__(self, devices: list[dict[str, Any]]) -> None:
        self.devices = devices
        self.played_on: list[str] = []
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/me/player/devices":
            return httpx.Response(200, json={"devices": self.devices})
        if request.url.path == "/v1/search":
            return httpx.Response(200, json={"tracks": {"items": [TRACK]}})
        if "device_id" not in request.url.params:
            return httpx.Response(404, json={"error": {"reason": "NO_ACTIVE_DEVICE"}})
        self.played_on.append(request.url.params["device_id"])
        return httpx.Response(200, text="AcrBVN8Kq")


async def test_spotify_picks_the_open_computer_when_nothing_is_active() -> None:
    player = Player([{**PC, "id": "tv", "is_restricted": True}, PHONE, PC])
    tools = by_name(spotify_tools(Tokens(), player.http))
    assert "Desk PC" in await tools["spotify_play"].handler({"query": "blue", "kind": "track"}, CTX)
    await tools["spotify_control"].handler({"action": "resume"}, CTX)
    assert player.played_on == ["pc", "pc"]


async def test_spotify_is_opened_on_the_computer_when_it_is_closed() -> None:
    player = Player([])

    async def open_it(ctx: ToolContext) -> bool:
        player.devices = [PC]
        return True

    tools = by_name(spotify_tools(Tokens(), player.http, open_app=open_it, wait_s=0))
    await tools["spotify_play"].handler({"query": "blue", "kind": "track"}, CTX)
    assert player.played_on == ["pc"]


async def test_spotify_says_so_when_it_cannot_be_opened() -> None:
    async def not_there(ctx: ToolContext) -> bool:
        return False

    player = Player([])
    tools = by_name(spotify_tools(Tokens(), player.http, open_app=not_there, wait_s=0))
    with pytest.raises(ToolFailure, match="Open Spotify"):
        await tools["spotify_play"].handler({"query": "blue", "kind": "track"}, CTX)
    with pytest.raises(ToolFailure, match="Nothing is playing"):  # pausing never starts the app
        await tools["spotify_control"].handler({"action": "pause"}, CTX)


async def test_twitch_shows_followed_channels_that_are_live() -> None:
    stream = {"user_name": "Kim", "game_name": "Chess", "viewer_count": 1500, "title": "hi"}
    fake = FakeService({"GET /helix/users": {"data": [{"id": "7"}]}, "GET /helix/streams/followed": {"data": [stream]}})
    text = await twitch_tool(Tokens(), fake.http).handler({}, CTX)
    assert "Kim: Chess, 1,500 watching" in text
    assert fake.seen[1].url.params["user_id"] == "7" and fake.seen[1].headers["Client-Id"] == "twitch-app"


STATES = [
    {"entity_id": "light.desk", "state": "on", "attributes": {"friendly_name": "Desk lamp"}},
    {"entity_id": "lock.front", "state": "locked", "attributes": {"friendly_name": "Front door"}},
    {"entity_id": "update.core", "state": "off", "attributes": {}},
]


async def test_home_lists_devices_and_acts_only_on_known_ones() -> None:
    fake = FakeService({"GET /api/states": STATES, "POST /api/services/light/turn_off": []})
    tools = by_name(home_tools(HomeAssistant("http://ha.local:8123/", "t", fake.http)))
    listing = await tools["home_devices"].handler({}, CTX)
    assert "Desk lamp (light.desk): on" in listing and "update.core" not in listing
    args = {"devices": ["light.desk"], "action": "turn_off"}
    assert "Desk lamp" in await tools["home_control"].handler(args, CTX)
    assert json.loads(fake.seen[-1].content) == {"entity_id": ["light.desk"]}
    for bad in (
        {"devices": ["light.nope"], "action": "turn_off"},
        {"devices": ["light.desk"], "action": "unlock"},
    ):
        with pytest.raises(ToolFailure):
            await tools["home_control"].handler(bad, CTX)


async def test_locks_and_doors_always_ask_even_when_the_lights_do_not() -> None:
    fake = FakeService({"GET /api/states": STATES, "POST /api/services/lock/unlock": []})
    tools = by_name(home_tools(HomeAssistant("http://ha.local:8123", "t", fake.http)))
    assert not tools["home_control"].requires_confirm(RELAXED) and tools["home_secure"].requires_confirm(RELAXED)
    with pytest.raises(ToolFailure):  # the relaxed tool can't reach a lock
        await tools["home_control"].handler({"devices": ["lock.front"], "action": "unlock"}, CTX)
    await tools["home_secure"].handler({"devices": ["lock.front"], "action": "unlock"}, CTX)
    assert fake.seen[-1].url.path == "/api/services/lock/unlock"


PLAID = {
    "POST /link/token/create": {"link_token": "link-1", "hosted_link_url": "https://secure.plaid.com/hl/1"},
    "POST /link/token/get": {
        "link_sessions": [
            {"results": {"item_add_results": [{"public_token": "pub-1", "institution": {"name": "Test Bank"}}]}}
        ]
    },
    "POST /item/public_token/exchange": {"access_token": "bank-token-1"},
    "POST /item/remove": {},
    "POST /transactions/get": {
        "accounts": [
            {
                "name": "Checking",
                "type": "depository",
                "balances": {"current": 100.0, "available": 90.5, "iso_currency_code": "USD"},
            }
        ],
        "transactions": [
            {"date": "2026-12-23", "amount": 12.5, "merchant_name": "Cafe", "iso_currency_code": "USD"},
            {"date": "2026-12-22", "amount": -500, "name": "Payroll", "iso_currency_code": "USD"},
        ],
        "total_transactions": 2,
    },
}


@pytest.mark.integration
async def test_plaid_connects_a_bank_reads_it_and_disconnects(
    db_session: Any, db_session_factory: Any, redis_url: str, redis_client: Any
) -> None:
    db_session.execute(insert(Integrations).values(name="plaid", enabled=True, status="not_configured"))
    redis = Redis.from_url(redis_url, decode_responses=True)
    vault = CredentialVault(
        Fernet.generate_key().decode(), db_session_factory, clock=lambda: datetime(2026, 12, 24, tzinfo=UTC)
    )
    fake = FakeService(PLAID)
    plaid = PlaidAccounts("id", "sekrit", "http://localhost:3000", vault, OAuthStateStore(redis), fake.http)

    assert (await plaid.start()).startswith("https://secure.plaid.com/")
    sent = json.loads(fake.seen[0].content)
    back = parse_qs(urlsplit(sent["hosted_link"]["completion_redirect_uri"]).query)
    assert sent["products"] == ["transactions"]  # read-only: nothing that can move money
    await plaid.finish(back["state"][0])
    with pytest.raises(SignInError, match="expired"):
        await plaid.finish(back["state"][0])

    text = await finance_tool(plaid).handler({"days": 7}, CTX)
    assert "Test Bank" in text and "Checking" in text and "90.50 USD available" in text
    assert "Spent 12.50 USD" in text and "Received 500.00 USD" in text and "Cafe" in text and "bank-token" not in text
    window = json.loads(fake.seen[-1].content)
    assert window["end_date"] == "2026-12-24" and window["start_date"] == str((CTX.now - timedelta(days=7)).date())

    assert await plaid.disconnect() == "revoked"
    assert fake.seen[-1].url.path == "/item/remove"
    with pytest.raises(SignInError, match="isn't connected"):
        await finance_tool(plaid).handler({}, CTX)
    await redis.aclose()
