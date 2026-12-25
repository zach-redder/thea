"""YouTube: Zach's channel and how his latest videos are doing. Read-only."""

from __future__ import annotations

from typing import Any

import httpx

from thea_agent.integrations.google import GoogleApi
from thea_agent.integrations.google_calendar import Tokens
from thea_agent.integrations.oauth import YOUTUBE
from thea_agent.tools.registry import ToolContext, ToolSpec

API = "https://www.googleapis.com/youtube/v3"
VIDEOS = 10


def _count(stats: dict[str, Any], key: str, noun: str) -> str:
    return f"{int(stats[key]):,} {noun}" if key in stats else f"{noun} hidden"


def youtube_tool(tokens: Tokens, http: httpx.AsyncClient) -> ToolSpec:
    api = GoogleApi(YOUTUBE, "YouTube", tokens, http)

    async def get(path: str, **params: str | int) -> list[dict[str, Any]]:
        return list((await api.send("GET", f"{API}/{path}", params=params)).get("items") or [])

    async def report(args: dict[str, Any], ctx: ToolContext) -> str:
        channels = await get("channels", part="snippet,statistics,contentDetails", mine="true")
        if not channels:
            return "That Google account has no YouTube channel."
        channel = channels[0]
        stats = channel["statistics"]
        counts = [("subscriberCount", "subscribers"), ("viewCount", "views"), ("videoCount", "videos")]
        lines = [f"{channel['snippet']['title']}: {', '.join(_count(stats, k, n) for k, n in counts)}"]
        uploads = channel["contentDetails"]["relatedPlaylists"].get("uploads")
        if uploads and int(stats.get("videoCount", 0)):  # an empty channel's uploads list doesn't exist yet
            items = await get("playlistItems", part="contentDetails", playlistId=uploads, maxResults=VIDEOS)
            ids = ",".join(str(i["contentDetails"]["videoId"]) for i in items)
            for v in await get("videos", part="snippet,statistics", id=ids) if ids else []:
                counts = [("viewCount", "views"), ("likeCount", "likes"), ("commentCount", "comments")]
                numbers = ", ".join(_count(v["statistics"], k, n) for k, n in counts)
                lines.append(f"- {v['snippet']['title']} ({str(v['snippet']['publishedAt'])[:10]}): {numbers}")
        return "\n".join(lines)

    return ToolSpec(
        name="youtube_channel",
        outside=True,
        group="youtube_channel",
        description="Zach's YouTube channel: subscribers, views and how his latest videos are doing.",
        input_schema={"type": "object", "properties": {}},
        handler=report,
        activity="Checking your channel",
        needs_connection=True,
    )
