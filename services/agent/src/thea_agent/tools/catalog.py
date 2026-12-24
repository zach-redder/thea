"""Every tool THEA has, in one list. The app builds its registry here; tests check the whole catalog."""

from __future__ import annotations

import httpx

from thea_agent.integrations.directions import directions_tool
from thea_agent.integrations.discord import Discord, discord_tools
from thea_agent.integrations.github import GitHub, github_tools
from thea_agent.integrations.google_auth import GoogleAuthError
from thea_agent.integrations.google_calendar import GoogleCalendar, Tokens, calendar_tools
from thea_agent.integrations.keys import ConnectorKeys
from thea_agent.integrations.notion import Notion, notion_tools
from thea_agent.integrations.platforms import Platform, Render, Supabase, Vercel, platform_tools
from thea_agent.integrations.steam import Steam, steam_tool
from thea_agent.integrations.web import Links, PageReader, WebSearch, web_tools
from thea_agent.tools.native.weather import weather_tool
from thea_agent.tools.registry import ToolRegistry


class _NotSignedIn:
    async def access_token(self, integration: str) -> str:
        raise GoogleAuthError("Google isn't connected.")


class _NoLinks:
    async def add(self, session_id: int, urls: list[str]) -> None: ...

    async def allowed(self, session_id: int, url: str) -> bool:
        return False


def make_platforms(http: httpx.AsyncClient, keys: ConnectorKeys) -> list[Platform]:
    return [Vercel(keys.vercel, http, keys.vercel_team), Supabase(keys.supabase, http), Render(keys.render, http)]


def build_registry(
    http: httpx.AsyncClient | None = None,
    *,
    keys: ConnectorKeys | None = None,
    tokens: Tokens | None = None,
    links: Links | None = None,
) -> ToolRegistry:
    http = http or httpx.AsyncClient()
    keys = keys or ConnectorKeys()
    tokens = tokens or _NotSignedIn()
    return ToolRegistry(
        [
            weather_tool(http),
            *github_tools(GitHub(keys.github, http)),
            *calendar_tools(GoogleCalendar(tokens, http)),
            *web_tools(WebSearch(keys.brave, http), PageReader(http), links or _NoLinks()),
            directions_tool(keys.google_maps, http),
            *platform_tools(make_platforms(http, keys)),
            *notion_tools(Notion(keys.notion, http)),
            *discord_tools(Discord(keys.discord, http)),
            steam_tool(Steam(keys.steam, keys.steam_id, http)),
        ]
    )
