"""Read-only status of the places Zach's projects run: Vercel, Supabase and Render.

Each has the same two views: `report` answers a question, `news` is what's worth knowing unasked (a
deploy that is currently broken). News goes into the system prompt, so it carries project names only,
reduced to plain characters; commit messages and branch names stay in the fenced tool output.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.integrations.http import call
from thea_agent.tools.registry import ToolContext, ToolSpec
from thea_db.awareness_store import AwarenessStore
from thea_db.db import transaction
from thea_db.repositories import tool_repo

SYNC_TTL_S = 45 * 60  # three missed 15-minute syncs and it goes quiet
MAX_SERVICES = 20


class Platform(Protocol):
    # `name` is the thea.integrations row; its thea.tools row is `<name>_status`.
    @property
    def name(self) -> str: ...
    @property
    def label(self) -> str: ...

    @property
    def configured(self) -> bool: ...
    async def report(self, now: datetime) -> str: ...
    async def news(self) -> list[str]: ...


def _safe(name: object) -> str:
    return re.sub(r"[^\w .-]", "", str(name))[:60]


def _ago(then: datetime, now: datetime) -> str:
    minutes = max(0, int((now - then).total_seconds() // 60))
    for size, unit in ((1440, "day"), (60, "hour")):
        if minutes >= size:
            count = minutes // size
            return f"{count} {unit}{'s' if count > 1 else ''} ago"
    return f"{minutes} min ago"


class _Client:
    name = ""
    label = ""

    def __init__(self, token: str | None, http: httpx.AsyncClient) -> None:
        self._token = token
        self._http = http

    @property
    def configured(self) -> bool:
        return bool(self._token)

    async def _get(self, url: str, **params: str | int) -> Any:
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}
        return await call(self._http, self.label, "GET", url, params=params, headers=headers)


VERCEL_WORDS = {"READY": "live", "ERROR": "failed", "CANCELED": "canceled", "BLOCKED": "blocked"}


class Vercel(_Client):
    name = "vercel"
    label = "Vercel"

    def __init__(self, token: str | None, http: httpx.AsyncClient, team: str | None = None) -> None:
        super().__init__(token, http)
        self._team = team

    async def _latest(self) -> list[dict[str, Any]]:
        """The newest deployment of each project and environment."""
        extra = {"teamId": self._team} if self._team else {}
        data = await self._get("https://api.vercel.com/v7/deployments", limit=50, **extra)
        latest: dict[tuple[str, str], dict[str, Any]] = {}
        for d in sorted(data.get("deployments") or [], key=lambda d: -int(d["createdAt"])):
            latest.setdefault((str(d["name"]), str(d.get("target") or "preview")), d)
        return list(latest.values())

    async def report(self, now: datetime) -> str:
        lines = []
        for d in await self._latest():
            state = str(d.get("state") or d.get("readyState") or "")
            meta = d.get("meta") or {}
            where = [str(d.get("target") or "preview")]
            if branch := meta.get("githubCommitRef"):
                where.append(str(branch))
            made = datetime.fromtimestamp(int(d["createdAt"]) / 1000, UTC)
            line = f"- {d['name']}: {VERCEL_WORDS.get(state, state.lower())} ({', '.join(where)}), {_ago(made, now)}"
            if message := meta.get("githubCommitMessage"):
                line += f': "{str(message).splitlines()[0][:100]}"'
            lines.append(line)
        return "Latest Vercel deployments:\n" + "\n".join(lines) if lines else "No Vercel deployments."

    async def news(self) -> list[str]:
        return [
            f"Vercel: the latest production deploy of {_safe(d['name'])} failed"
            for d in await self._latest()
            if d.get("target") == "production" and (d.get("state") or d.get("readyState")) == "ERROR"
        ]


class Render(_Client):
    name = "render"
    label = "Render"

    async def _services(self) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
        """Each service with its latest deploy (None when suspended or never deployed)."""
        listed = await self._get("https://api.render.com/v1/services", limit=MAX_SERVICES)
        services = [item["service"] for item in listed]

        async def latest(service: dict[str, Any]) -> dict[str, Any] | None:
            if service.get("suspended") == "suspended":
                return None
            deploys = await self._get(f"https://api.render.com/v1/services/{service['id']}/deploys", limit=1)
            return deploys[0]["deploy"] if deploys else None

        return list(zip(services, await asyncio.gather(*map(latest, services)), strict=True))

    async def report(self, now: datetime) -> str:
        lines = []
        for service, deploy in await self._services():
            state = "suspended" if service.get("suspended") == "suspended" else "never deployed"
            if deploy:
                made = datetime.fromisoformat(str(deploy["createdAt"]).replace("Z", "+00:00"))
                state = f"{str(deploy['status']).replace('_', ' ')}, {_ago(made, now)}"
            lines.append(f"- {service['name']} ({str(service.get('type')).replace('_', ' ')}): {state}")
        return "Render services:\n" + "\n".join(lines) if lines else "No Render services."

    async def news(self) -> list[str]:
        return [
            f"Render: the latest deploy of {_safe(service['name'])} failed"
            for service, deploy in await self._services()
            if deploy and str(deploy.get("status")).endswith("_failed")
        ]


class Supabase(_Client):
    name = "supabase"
    label = "Supabase"
    # Not INACTIVE: a paused free project is normal, and would be "news" forever.
    BROKEN = frozenset({"ACTIVE_UNHEALTHY", "INIT_FAILED", "RESTORE_FAILED", "PAUSE_FAILED"})

    async def _projects(self) -> list[dict[str, Any]]:
        projects: list[dict[str, Any]] = await self._get("https://api.supabase.com/v1/projects")
        return projects

    async def report(self, now: datetime) -> str:
        lines = [
            f"- {p['name']} ({p.get('region')}): {str(p.get('status')).replace('_', ' ').lower()}"
            for p in await self._projects()
        ]
        return "Supabase projects:\n" + "\n".join(lines) if lines else "No Supabase projects."

    async def news(self) -> list[str]:
        return [
            f"Supabase: {_safe(p['name'])} is {str(p['status']).replace('_', ' ').lower()}"
            for p in await self._projects()
            if p.get("status") in self.BROKEN
        ]


class PlatformSync:
    def __init__(self, platform: Platform, awareness: AwarenessStore, session_factory: sessionmaker[Session]) -> None:
        self._platform = platform
        self._awareness = awareness
        self._factory = session_factory
        self.source = platform.name

    def _enabled(self) -> bool:
        with transaction(self._factory) as session:
            group = tool_repo.tool_groups(session).get(f"{self.source}_status")
        return group is not None and group.enabled

    async def run(self, now: datetime) -> None:
        if not self._platform.configured or not await asyncio.to_thread(self._enabled):
            await self._awareness.clear(self.source)
            return
        await self._awareness.publish(self.source, await self._platform.news(), at=now, ttl_s=SYNC_TTL_S)


ABOUT = {
    "vercel": "Latest Vercel deployment of each of Zach's projects: live, building or failed.",
    "render": "Zach's Render services and whether their latest deploy worked.",
    "supabase": "Zach's Supabase projects and whether they're healthy or paused.",
}


def platform_tools(platforms: Sequence[Platform]) -> list[ToolSpec]:
    def tool(platform: Platform) -> ToolSpec:
        async def status(args: dict[str, Any], ctx: ToolContext) -> str:
            return await platform.report(ctx.now)

        return ToolSpec(
            name=f"{platform.name}_status",
            group=f"{platform.name}_status",
            description=ABOUT[platform.name],
            input_schema={"type": "object", "properties": {}},
            handler=status,
            activity=f"Checking {platform.label}",
            is_available=lambda: platform.configured,
        )

    return [tool(p) for p in platforms]
