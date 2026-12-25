"""Read-only status of the places Zach's projects run: Vercel, Supabase and Render.

Each has the same two views: `report` answers a question, `projects` is how each one is doing. That
feeds the dashboard tiles, and any project's `problem` line is news THEA knows unasked. News goes into
the system prompt, so it carries project names only, reduced to plain characters; commit messages and
branch names stay in the fenced tool output.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

import httpx
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.integrations.http import call
from thea_agent.tools.registry import ToolContext, ToolSpec
from thea_db.awareness_store import AwarenessStore
from thea_db.db import transaction
from thea_db.repositories import tool_repo

SYNC_TTL_S = 45 * 60  # three missed 15-minute syncs and it goes quiet
MAX_SERVICES = 20


@dataclass(frozen=True)
class Project:
    name: str
    state: str
    health: Literal["ok", "problem", "idle"]  # idle: paused, building, or never deployed
    problem: str | None = None  # the line THEA should know about


class Platform(Protocol):
    # `name` is the thea.integrations row; its thea.tools row is `<name>_status`.
    @property
    def name(self) -> str: ...
    @property
    def label(self) -> str: ...

    @property
    def configured(self) -> bool: ...
    async def report(self, now: datetime) -> str: ...
    async def projects(self) -> list[Project]: ...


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

    async def projects(self) -> list[Project]:
        """By production deployment; previews come and go."""
        found = []
        for d in await self._latest():
            if d.get("target") != "production":
                continue
            state = str(d.get("state") or d.get("readyState") or "")
            words = VERCEL_WORDS.get(state, state.lower())
            if state == "ERROR":
                problem = f"Vercel: the latest production deploy of {_safe(d['name'])} failed"
                found.append(Project(str(d["name"]), words, "problem", problem))
            else:
                found.append(Project(str(d["name"]), words, "ok" if state == "READY" else "idle"))
        return found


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

    async def projects(self) -> list[Project]:
        found = []
        for service, deploy in await self._services():
            name = str(service["name"])
            if deploy is None:
                state = "suspended" if service.get("suspended") == "suspended" else "never deployed"
                found.append(Project(name, state, "idle"))
                continue
            status = str(deploy.get("status"))
            words = status.replace("_", " ")
            if status.endswith("_failed"):
                problem = f"Render: the latest deploy of {_safe(name)} failed"
                found.append(Project(name, words, "problem", problem))
            else:
                found.append(Project(name, words, "ok" if status == "live" else "idle"))
        return found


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

    async def projects(self) -> list[Project]:
        found = []
        for p in await self._projects():
            name, status = str(p["name"]), str(p.get("status"))
            words = status.replace("_", " ").lower()
            if status in self.BROKEN:
                found.append(Project(name, words, "problem", f"Supabase: {_safe(name)} is {words}"))
            else:
                found.append(Project(name, words, "ok" if status == "ACTIVE_HEALTHY" else "idle"))
        return found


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
            await self._awareness.clear_tiles(self.source)
            return
        projects = await self._platform.projects()
        news = [p.problem for p in projects if p.problem]
        await self._awareness.publish(self.source, news, at=now, ttl_s=SYNC_TTL_S)
        tiles = [
            {
                "platform": self._platform.label,
                "name": p.name,
                "state": p.state,
                "health": p.health,
                "checked_at": now.isoformat(),
            }
            for p in projects
        ]
        await self._awareness.publish_tiles(self.source, tiles, ttl_s=SYNC_TTL_S)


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
            outside=False,
            group=f"{platform.name}_status",
            description=ABOUT[platform.name],
            input_schema={"type": "object", "properties": {}},
            handler=status,
            activity=f"Checking {platform.label}",
            is_available=lambda: platform.configured,
        )

    return [tool(p) for p in platforms]
