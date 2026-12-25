"""Spotify: what's playing, play something, control playback. Needs Premium.

Spotify forgets which device is active after a few idle minutes and then answers 404, even with its app
open. So a device is picked here, and the app on the PC is opened when there is none.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from thea_agent.integrations.google_calendar import Tokens
from thea_agent.integrations.http import Refused, call, call_text
from thea_agent.integrations.oauth import SPOTIFY
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolOutput, ToolSpec
from thea_agent.tools.views import MusicView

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
# Where he most likely wants to hear it, when nothing is active.
PREFERRED = ["computer", "speaker", "smartphone"]
STARTING_UP_TRIES = 12  # the app takes several seconds to sign in and appear
NO_DEVICE = "Nothing is ready to play on. Open Spotify on a device, then ask again."

OpenApp = Callable[[ToolContext], Awaitable[bool]]


async def _cannot_open(ctx: ToolContext) -> bool:
    return False


def _best(devices: list[dict[str, Any]]) -> dict[str, Any] | None:
    def rank(device: dict[str, Any]) -> tuple[bool, int]:
        kind = str(device.get("type", "")).lower()
        return not device.get("is_active"), PREFERRED.index(kind) if kind in PREFERRED else len(PREFERRED)

    usable = [d for d in devices if d.get("id") and not d.get("is_restricted")]
    return min(usable, key=rank, default=None)


def _label(item: dict[str, Any]) -> str:
    artists = ", ".join(str(a["name"]) for a in item.get("artists") or [])
    return f"{item.get('name')} by {artists}" if artists else str(item.get("name"))


def spotify_tools(
    tokens: Tokens, http: httpx.AsyncClient, *, open_app: OpenApp = _cannot_open, wait_s: float = 1.0
) -> list[ToolSpec]:
    async def api(method: str, path: str, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {await tokens.access_token(SPOTIFY)}"}
        return await call(http, "Spotify", method, f"{API}{path}", headers=headers, **kwargs)

    async def command(method: str, path: str, **kwargs: Any) -> None:
        # What comes back from a command that worked isn't JSON, and says nothing.
        headers = {"Authorization": f"Bearer {await tokens.access_token(SPOTIFY)}"}
        await call_text(http, "Spotify", f"{API}{path}", method=method, headers=headers, **kwargs)

    async def device() -> dict[str, Any] | None:
        return _best((await api("GET", "/me/player/devices")).get("devices") or [])

    async def opened_device(ctx: ToolContext) -> dict[str, Any] | None:
        if not await open_app(ctx):
            return None
        for _ in range(STARTING_UP_TRIES):
            if found := await device():
                return found
            await asyncio.sleep(wait_s)
        return None

    async def player(
        ctx: ToolContext, method: str, path: str, *, starts: bool, params: dict[str, Any] | None = None, **kwargs: Any
    ) -> str | None:
        """The device it had to pick, if none was active. Only what `starts` music may open the app."""
        try:
            try:
                await command(method, path, params=params or {}, **kwargs)
                return None
            except Refused as err:
                if err.status != 404:
                    raise
            target = await device() or (await opened_device(ctx) if starts else None)
            if target is None:
                raise ToolFailure(NO_DEVICE if starts else "Nothing is playing on Spotify.")
            await command(method, path, params={**(params or {}), "device_id": target["id"]}, **kwargs)
            return str(target.get("name") or "your device")
        except Refused as err:
            if err.status == 404:
                raise ToolFailure(NO_DEVICE if starts else "Nothing is playing on Spotify.") from err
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
        body = {"uris": [best["uri"]]} if kind == "track" else {"context_uri": best["uri"]}
        where = await player(ctx, "PUT", "/me/player/play", starts=True, json=body)
        by = ", ".join(str(a["name"]) for a in best.get("artists") or []) or kind
        view = MusicView(title=str(best.get("name")), by=by)
        return ToolOutput(f"Playing {_label(best)}" + (f" on {where}" if where else ""), view=view)

    async def control(args: dict[str, Any], ctx: ToolContext) -> str:
        method, path, done = ACTIONS[str(args["action"])]
        params: dict[str, int] = {}
        if args["action"] == "volume":
            if "volume" not in args:
                raise ToolFailure("Say how loud, from 0 to 100.")
            params["volume_percent"] = int(args["volume"])
        await player(ctx, method, path, starts=args["action"] == "resume", params=params)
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
            description="Find something on Spotify and play it. If Spotify is closed, it's opened on the PC first.",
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
            timeout_s=40,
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
            timeout_s=40,
            summarize=lambda a: f"Spotify: {a['action']}" + (f" {a['volume']}%" if "volume" in a else ""),
            needs_connection=True,
        ),
    ]
