"""Every tool THEA has, in one list. The app builds its registry here; tests check the whole catalog."""

from __future__ import annotations

import httpx

from thea_agent.tools.native.weather import weather_tool
from thea_agent.tools.registry import ToolRegistry


def build_registry(http: httpx.AsyncClient | None = None) -> ToolRegistry:
    return ToolRegistry([weather_tool(http)])
