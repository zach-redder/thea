"""Steam: what Zach is playing, what he's played lately, and which friends are online. Read-only."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from thea_agent.integrations.http import Refused, call
from thea_agent.tools.registry import ToolContext, ToolSpec

API = "https://api.steampowered.com"
MAX_FRIENDS = 99  # the summaries call takes 100 ids, and one is his


class Steam:
    def __init__(self, key: str | None, steam_id: str | None, http: httpx.AsyncClient) -> None:
        self._key = key
        self._id = steam_id
        self._http = http

    @property
    def configured(self) -> bool:
        return bool(self._key and self._id)

    async def _get(self, path: str, **params: str | int) -> Any:
        # The key goes in a header, not the URL: request URLs end up in logs.
        headers = {"x-webapi-key": self._key or ""}
        return await call(self._http, "Steam", "GET", f"{API}{path}", params=params, headers=headers)

    async def _friends(self) -> list[str] | None:
        try:
            data = await self._get("/ISteamUser/GetFriendList/v1/", steamid=self._id or "")
        except Refused:  # how Steam answers when the list is private
            return None
        return [str(f["steamid"]) for f in (data.get("friendslist") or {}).get("friends") or []][:MAX_FRIENDS]

    async def report(self) -> str:
        me = self._id or ""
        recent, friends = await asyncio.gather(
            self._get("/IPlayerService/GetRecentlyPlayedGames/v1/", steamid=me, count=10), self._friends()
        )
        data = await self._get("/ISteamUser/GetPlayerSummaries/v2/", steamids=",".join([me, *(friends or [])]))
        players = {str(p["steamid"]): p for p in (data.get("response") or {}).get("players") or []}

        lines = []
        if playing := players.pop(me, {}).get("gameextrainfo"):
            lines.append(f"Playing now: {playing}")
        games = (recent.get("response") or {}).get("games") or []
        lines += [f"{g.get('name')}: {g['playtime_2weeks'] / 60:.1f} h in the last two weeks" for g in games]
        if not games:
            lines.append("Nothing played in the last two weeks.")
        if friends is None:
            lines.append("Zach's friend list is private, so friends can't be shown.")
        else:
            online = [
                str(p.get("personaname")) + (f" (playing {p['gameextrainfo']})" if p.get("gameextrainfo") else "")
                for p in players.values()
                if p.get("personastate")
            ]
            lines.append("Friends online: " + (", ".join(online) or "none"))
        return "\n".join(lines)


def steam_tool(steam: Steam) -> ToolSpec:
    async def activity(args: dict[str, Any], ctx: ToolContext) -> str:
        return await steam.report()

    return ToolSpec(
        name="steam_activity",
        outside=False,
        group="steam_activity",
        description="What Zach is playing on Steam, his recent games and hours, and which friends are online.",
        input_schema={"type": "object", "properties": {}},
        handler=activity,
        activity="Checking Steam",
        is_available=lambda: steam.configured,
    )
