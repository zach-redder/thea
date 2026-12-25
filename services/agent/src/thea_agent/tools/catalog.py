"""Every tool THEA has, in one list. The app builds its registry here; tests check the whole catalog."""

from __future__ import annotations

from collections.abc import Iterable

import httpx

from thea_agent.integrations.contacts import contacts_tool
from thea_agent.integrations.directions import directions_tool
from thea_agent.integrations.discord import Discord, discord_tools
from thea_agent.integrations.drive import drive_tools
from thea_agent.integrations.garmin import Garmin, garmin_tools
from thea_agent.integrations.github import GitHub, github_tools
from thea_agent.integrations.gmail import gmail_tools
from thea_agent.integrations.google_calendar import AppTokens, GoogleCalendar, calendar_tools
from thea_agent.integrations.home_assistant import HomeAssistant, home_tools
from thea_agent.integrations.keys import ConnectorKeys
from thea_agent.integrations.notion import Notion, notion_tools
from thea_agent.integrations.oauth import SignInError
from thea_agent.integrations.outlook import outlook_tools
from thea_agent.integrations.plaid import Bank, NoBank, finance_tool
from thea_agent.integrations.platforms import Platform, Render, Supabase, Vercel, platform_tools
from thea_agent.integrations.spotify import OpenApp, spotify_tools
from thea_agent.integrations.steam import Steam, steam_tool
from thea_agent.integrations.twitch import twitch_tool
from thea_agent.integrations.web import Links, PageReader, WebSearch, web_tools
from thea_agent.integrations.youtube import youtube_tool
from thea_agent.tools.native.weather import weather_tool
from thea_agent.tools.registry import ToolRegistry, ToolSpec


class _NotSignedIn:
    async def access_token(self, integration: str) -> str:
        raise SignInError("That account isn't connected.")

    def client_id(self, integration: str) -> str:
        return ""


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
    tokens: AppTokens | None = None,
    links: Links | None = None,
    bank: Bank | None = None,
    home: HomeAssistant | None = None,
    open_spotify: OpenApp | None = None,
    own: Iterable[ToolSpec] = (),  # tools over THEA's own data, which need the database
) -> ToolRegistry:
    http = http or httpx.AsyncClient()
    keys = keys or ConnectorKeys()
    tokens = tokens or _NotSignedIn()
    return ToolRegistry(
        [
            weather_tool(http),
            *github_tools(GitHub(keys.github, http)),
            *calendar_tools(GoogleCalendar(tokens, http)),
            *web_tools(WebSearch(keys.brave, http), PageReader(), links or _NoLinks()),
            directions_tool(keys.google_maps, http),
            *platform_tools(make_platforms(http, keys)),
            *notion_tools(Notion(keys.notion, http)),
            *discord_tools(Discord(keys.discord, http)),
            *garmin_tools(Garmin(keys.garmin, http)),
            steam_tool(Steam(keys.steam, keys.steam_id, http)),
            *gmail_tools(tokens, http),
            *drive_tools(tokens, http),
            contacts_tool(tokens, http),
            youtube_tool(tokens, http),
            *outlook_tools(tokens, http),
            *(spotify_tools(tokens, http, open_app=open_spotify) if open_spotify else spotify_tools(tokens, http)),
            twitch_tool(tokens, http),
            *home_tools(home or HomeAssistant(keys.home_assistant_url, keys.home_assistant, http)),
            finance_tool(bank or NoBank()),
            *own,
        ]
    )
