"""Twitch: which of the channels Zach follows are live. Read-only."""

from __future__ import annotations

from typing import Any

import httpx

from thea_agent.integrations.google_calendar import AppTokens
from thea_agent.integrations.http import call
from thea_agent.integrations.oauth import TWITCH
from thea_agent.tools.registry import ToolContext, ToolSpec

API = "https://api.twitch.tv/helix"
SHOWN = 20


def twitch_tool(tokens: AppTokens, http: httpx.AsyncClient) -> ToolSpec:
    async def get(path: str, **params: str | int) -> list[dict[str, Any]]:
        headers = {
            "Authorization": f"Bearer {await tokens.access_token(TWITCH)}",
            "Client-Id": tokens.client_id(TWITCH),
        }
        return list(
            (await call(http, "Twitch", "GET", f"{API}{path}", params=params, headers=headers)).get("data") or []
        )

    async def live(args: dict[str, Any], ctx: ToolContext) -> str:
        me = await get("/users")
        streams = await get("/streams/followed", user_id=str(me[0]["id"]), first=SHOWN) if me else []
        lines = [f"- {s['user_name']}: {s['game_name']}, {s['viewer_count']:,} watching. {s['title']}" for s in streams]
        return "\n".join(lines) or "No one Zach follows is live."

    return ToolSpec(
        name="twitch_live",
        group="twitch_live",
        description="Which Twitch channels Zach follows are live now.",
        input_schema={"type": "object", "properties": {}},
        handler=live,
        activity="Checking Twitch",
        needs_connection=True,
    )
