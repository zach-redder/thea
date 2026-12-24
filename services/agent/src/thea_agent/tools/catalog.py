"""Every tool THEA has, in one list. The app builds its registry here; tests check the whole catalog."""

from __future__ import annotations

import httpx

from thea_agent.integrations.github import GitHub, github_tools
from thea_agent.tools.native.weather import weather_tool
from thea_agent.tools.registry import ToolRegistry


def build_registry(http: httpx.AsyncClient | None = None, *, github: GitHub | None = None) -> ToolRegistry:
    github = github or GitHub(None, http or httpx.AsyncClient())
    return ToolRegistry([weather_tool(http), *github_tools(github)])
