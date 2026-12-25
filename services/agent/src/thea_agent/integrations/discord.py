"""Discord through a bot Zach adds to his servers: read a channel, and post after he approves.

A bot sees only the servers it's invited to, and never his direct messages. Logging in as his own
account ("self-bot") would, but Discord bans accounts for it.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from thea_agent.integrations.http import call
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

API = "https://discord.com/api/v10"
GROUP = "discord_manage"
TEXT_CHANNELS = (0, 5)  # text and announcement
MAX_MESSAGE = 2000


class Discord:
    def __init__(self, token: str | None, http: httpx.AsyncClient) -> None:
        self._token = token
        self._http = http

    @property
    def configured(self) -> bool:
        return bool(self._token)

    async def _send(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bot {self._token}"}
        return await call(self._http, "Discord", method, f"{API}{path}", headers=headers, **kwargs)

    async def channels(self) -> list[tuple[str, str]]:
        """("Server/#channel", id) for every text channel in the bot's servers."""
        guilds = await self._send("GET", "/users/@me/guilds")
        lists = await asyncio.gather(*(self._send("GET", f"/guilds/{g['id']}/channels") for g in guilds))
        return [
            (f"{guild['name']}/#{c['name']}", str(c["id"]))
            for guild, found in zip(guilds, lists, strict=True)
            for c in found
            if c.get("type") in TEXT_CHANNELS
        ]

    async def _channel_id(self, name: str) -> str:
        ids = [i for n, i in await self.channels() if n.casefold() == name.strip().casefold()]
        if len(ids) != 1:
            found = "no" if not ids else "more than one"
            raise ToolFailure(
                f"There is {found} channel with that name. Use Server/#channel, as discord_channels shows."
            )
        return ids[0]

    async def messages(self, channel: str, limit: int) -> list[dict[str, Any]]:
        """Oldest first."""
        path = f"/channels/{await self._channel_id(channel)}/messages"
        newest_first: list[dict[str, Any]] = await self._send("GET", path, params={"limit": limit})
        return newest_first[::-1]

    async def post(self, channel: str, text: str) -> None:
        # An empty `parse` list means @everyone and @names in the text notify nobody.
        body = {"content": text, "allowed_mentions": {"parse": []}}
        await self._send("POST", f"/channels/{await self._channel_id(channel)}/messages", json=body)


def discord_tools(discord: Discord) -> list[ToolSpec]:
    async def channels(args: dict[str, Any], ctx: ToolContext) -> str:
        return "\n".join(f"- {name}" for name, _ in await discord.channels()) or "The bot isn't in any server yet."

    async def messages(args: dict[str, Any], ctx: ToolContext) -> str:
        tz = ZoneInfo(ctx.timezone) if ctx.timezone else UTC
        lines = []
        for m in await discord.messages(str(args["channel"]), int(args.get("limit") or 20)):
            at = datetime.fromisoformat(str(m["timestamp"])).astimezone(tz)
            who = (m.get("author") or {}).get("global_name") or (m.get("author") or {}).get("username") or "someone"
            when = f"{at:%a} {at.day} {at:%b} {at.hour % 12 or 12}:{at:%M %p}"
            lines.append(f"[{when}] {who}: {m.get('content') or '(no text)'}")
        return "\n".join(lines) or "No messages there."

    async def send(args: dict[str, Any], ctx: ToolContext) -> str:
        await discord.post(str(args["channel"]), str(args["text"]))
        return "Posted."

    channel = {"type": "string", "minLength": 1, "maxLength": 210, "description": "Server/#channel"}
    return [
        ToolSpec(
            name="discord_channels",
            outside=True,
            group=GROUP,
            description="The Discord channels THEA's bot can see, as Server/#channel.",
            input_schema={"type": "object", "properties": {}},
            handler=channels,
            activity="Checking Discord",
            is_available=lambda: discord.configured,
        ),
        ToolSpec(
            name="discord_messages",
            outside=True,
            group=GROUP,
            description="Recent messages in one Discord channel. Zach's direct messages aren't available.",
            input_schema={
                "type": "object",
                "properties": {"channel": channel, "limit": {"type": "integer", "minimum": 1, "maximum": 50}},
                "required": ["channel"],
            },
            handler=messages,
            activity="Reading Discord",
            is_available=lambda: discord.configured,
        ),
        ToolSpec(
            name="discord_send",
            group=GROUP,
            description=(
                "Post in a Discord channel as THEA's bot (not as Zach). Only when he asks; he approves the exact text."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "channel": channel,
                    "text": {"type": "string", "minLength": 1, "maxLength": MAX_MESSAGE},
                },
                "required": ["channel", "text"],
            },
            handler=send,
            writes=True,
            activity="Posting to Discord",
            summarize=lambda a: f"Post in {a.get('channel')} as THEA's bot",
            is_available=lambda: discord.configured,
        ),
    ]
