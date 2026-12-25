"""Spotify: what's playing, play something, control playback. Needs Premium and Spotify open on a device."""

from __future__ import annotations

from typing import Any

import httpx

from thea_agent.integrations.google_calendar import Tokens
from thea_agent.integrations.http import Refused, call
from thea_agent.integrations.oauth import SPOTIFY
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

API = "https://api.spotify.com/v1"
GROUP = "spotify_control"
KINDS = ["track", "album", "artist", "playlist"]
ACTIONS = {
    "pause": ("PUT", "/me/player/pause", "Paused."),
    "resume": ("PUT", "/me/player/play", "Playing again."),
    "next": ("POST", "/me/player/next", "Skipped."),
    "previous": ("POST", "/me/player/previous", "Went back."),
    "volume": ("PUT", "/me/player/volume", "Volume set."),
}


def _label(item: dict[str, Any]) -> str:
    artists = ", ".join(str(a["name"]) for a in item.get("artists") or [])
    return f"{item.get('name')} by {artists}" if artists else str(item.get("name"))


def spotify_tools(tokens: Tokens, http: httpx.AsyncClient) -> list[ToolSpec]:
    async def api(method: str, path: str, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {await tokens.access_token(SPOTIFY)}"}
        return await call(http, "Spotify", method, f"{API}{path}", headers=headers, **kwargs)

    async def player(method: str, path: str, **kwargs: Any) -> None:
        try:
            await api(method, path, **kwargs)
        except Refused as err:
            if err.status == 404:
                raise ToolFailure("Nothing is ready to play on. Open Spotify on a device, then ask again.") from err
            raise ToolFailure("Spotify refused that. Playback control needs Spotify Premium.") from err

    async def now(args: dict[str, Any], ctx: ToolContext) -> str:
        state = await api("GET", "/me/player")
        if not state.get("item"):
            return "Nothing is playing."
        device = (state.get("device") or {}).get("name", "an unnamed device")
        return f"{'Playing' if state.get('is_playing') else 'Paused:'} {_label(state['item'])} on {device}"

    async def play(args: dict[str, Any], ctx: ToolContext) -> str:
        kind = str(args["kind"])
        found = await api("GET", "/search", params={"q": args["query"], "type": kind, "limit": 5})
        # Spotify leaves gaps (null) in its lists.
        items = [i for i in (found.get(f"{kind}s") or {}).get("items") or [] if i]
        if not items:
            raise ToolFailure(f"She couldn't find that {kind} on Spotify.")
        best = items[0]
        await player(
            "PUT", "/me/player/play", json={"uris": [best["uri"]]} if kind == "track" else {"context_uri": best["uri"]}
        )
        return f"Playing {_label(best)}"

    async def control(args: dict[str, Any], ctx: ToolContext) -> str:
        method, path, done = ACTIONS[str(args["action"])]
        params: dict[str, int] = {}
        if args["action"] == "volume":
            if "volume" not in args:
                raise ToolFailure("Say how loud, from 0 to 100.")
            params["volume_percent"] = int(args["volume"])
        await player(method, path, params=params)
        return done

    return [
        ToolSpec(
            name="spotify_now",
            outside=False,
            group=GROUP,
            description="What's playing on Zach's Spotify, and on which device.",
            input_schema={"type": "object", "properties": {}},
            handler=now,
            activity="Checking Spotify",
            needs_connection=True,
        ),
        ToolSpec(
            name="spotify_play",
            group=GROUP,
            description="Find something on Spotify and play it on Zach's active device.",
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": 200, "description": "Name, and artist"},
                    "kind": {"type": "string", "enum": KINDS},
                },
                "required": ["query", "kind"],
            },
            handler=play,
            writes=True,
            act_then_tell=True,
            activity="Putting that on",
            summarize=lambda a: f'Play the {a["kind"]} "{a["query"]}" on Spotify',
            needs_connection=True,
        ),
        ToolSpec(
            name="spotify_control",
            group=GROUP,
            description="Pause, resume, skip, go back, or set the volume on Spotify.",
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "volume": {"type": "integer", "minimum": 0, "maximum": 100},
                },
                "required": ["action"],
            },
            handler=control,
            writes=True,
            act_then_tell=True,
            activity="Adjusting the music",
            summarize=lambda a: f"Spotify: {a['action']}" + (f" {a['volume']}%" if "volume" in a else ""),
            needs_connection=True,
        ),
    ]
