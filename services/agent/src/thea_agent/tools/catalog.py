"""Every tool THEA has, in one list. The app builds its registry here; tests check the whole catalog."""

from __future__ import annotations

import httpx

from thea_agent.integrations.github import GitHub, github_tools
from thea_agent.integrations.google_auth import GoogleAuthError
from thea_agent.integrations.google_calendar import GoogleCalendar, calendar_tools
from thea_agent.tools.native.weather import weather_tool
from thea_agent.tools.registry import ToolRegistry


class _NotSignedIn:
    async def access_token(self, integration: str) -> str:
        raise GoogleAuthError("Google isn't connected.")


def build_registry(
    http: httpx.AsyncClient | None = None, *, github: GitHub | None = None, calendar: GoogleCalendar | None = None
) -> ToolRegistry:
    github = github or GitHub(None, http or httpx.AsyncClient())
    calendar = calendar or GoogleCalendar(_NotSignedIn(), http or httpx.AsyncClient())
    return ToolRegistry([weather_tool(http), *github_tools(github), *calendar_tools(calendar)])
