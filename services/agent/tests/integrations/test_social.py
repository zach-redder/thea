"""Discord (as a bot) and Steam. Synthetic people and servers."""

import json
from typing import Any

import pytest
from connector_fakes import CTX, FakeService, by_name

from thea_agent.integrations.discord import Discord, discord_tools
from thea_agent.integrations.steam import Steam, steam_tool
from thea_agent.tools.registry import ToolFailure

DISCORD: dict[str, Any] = {
    "GET /api/v10/users/@me/guilds": [{"id": "1", "name": "Pals"}],
    "GET /api/v10/guilds/1/channels": [
        {"id": "11", "name": "general", "type": 0},
        {"id": "12", "name": "Voice", "type": 2},
    ],
    "GET /api/v10/channels/11/messages": [
        {"content": "second", "timestamp": "2026-12-24T16:00:00+00:00", "author": {"username": "kim"}},
        {"content": "first", "timestamp": "2026-12-24T15:00:00+00:00", "author": {"username": "sam"}},
    ],
    "POST /api/v10/channels/11/messages": {"id": "99"},
}


async def test_discord_reads_a_channel_by_name_oldest_first() -> None:
    fake = FakeService(DISCORD)
    tools = by_name(discord_tools(Discord("t", fake.http)))
    listing = await tools["discord_channels"].handler({}, CTX)
    assert "Pals/#general" in listing and "Voice" not in listing
    text = await tools["discord_messages"].handler({"channel": "pals/#General"}, CTX)
    assert text.index("sam: first") < text.index("kim: second") and "10:00 AM" in text
    assert fake.seen[0].headers["Authorization"] == "Bot t"


async def test_discord_sending_asks_shows_the_channel_and_pings_nobody() -> None:
    fake = FakeService(DISCORD)
    send = by_name(discord_tools(Discord("t", fake.http)))["discord_send"]
    args = {"channel": "Pals/#general", "text": "hi @everyone"}
    assert send.requires_confirm(None) and send.summarize(args) == "Post in Pals/#general as THEA's bot"
    await send.handler(args, CTX)
    assert json.loads(fake.seen[-1].content) == {"content": "hi @everyone", "allowed_mentions": {"parse": []}}
    with pytest.raises(ToolFailure, match="channel"):
        await send.handler({"channel": "Pals/#nope", "text": "x"}, CTX)


async def test_steam_shows_recent_games_and_friends_online() -> None:
    fake = FakeService(
        {
            "GET /IPlayerService/GetRecentlyPlayedGames/v1/": {
                "response": {"games": [{"name": "Space Game", "playtime_2weeks": 90, "playtime_forever": 600}]}
            },
            "GET /ISteamUser/GetFriendList/v1/": {"friendslist": {"friends": [{"steamid": "2"}, {"steamid": "3"}]}},
            "GET /ISteamUser/GetPlayerSummaries/v2/": {
                "response": {
                    "players": [
                        {"steamid": "1", "personaname": "me", "personastate": 1, "gameextrainfo": "Space Game"},
                        {"steamid": "2", "personaname": "kim", "personastate": 1, "gameextrainfo": "Chess"},
                        {"steamid": "3", "personaname": "sam", "personastate": 0},
                    ]
                }
            },
        }
    )
    text = await steam_tool(Steam("k", "1", fake.http)).handler({}, CTX)
    assert "Playing now: Space Game" in text and "Space Game: 1.5 h in the last two weeks" in text
    assert "kim (playing Chess)" in text and "sam" not in text


async def test_a_private_steam_friend_list_does_not_hide_the_rest() -> None:
    fake = FakeService(
        {
            "GET /IPlayerService/GetRecentlyPlayedGames/v1/": {"response": {}},
            "GET /ISteamUser/GetPlayerSummaries/v2/": {"response": {"players": [{"steamid": "1", "personastate": 0}]}},
        }
    )
    text = await steam_tool(Steam("k", "1", fake.http)).handler({}, CTX)
    assert "friend list is private" in text and "Nothing played" in text
