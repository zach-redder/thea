"""Notion: find and read pages, and create new ones after Zach approves.

Uses an internal integration token, which sees only the pages Zach shares with it.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from thea_agent.integrations.http import call
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

API = "https://api.notion.com/v1"
VERSION = "2026-03-11"
GROUP = "notion_manage"
RESULTS = 10
_ID = re.compile(r"[0-9a-fA-F]{8}-?(?:[0-9a-fA-F]{4}-?){3}[0-9a-fA-F]{12}")


def title_of(page: dict[str, Any]) -> str:
    for prop in (page.get("properties") or {}).values():
        if prop.get("type") == "title":
            return "".join(str(t.get("plain_text", "")) for t in prop.get("title") or []) or "(untitled)"
    return "(untitled)"


class Notion:
    def __init__(self, token: str | None, http: httpx.AsyncClient) -> None:
        self._token = token
        self._http = http

    @property
    def configured(self) -> bool:
        return bool(self._token)

    async def _send(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {self._token}", "Notion-Version": VERSION}
        return await call(self._http, "Notion", method, f"{API}{path}", headers=headers, **kwargs)

    async def search(self, query: str) -> list[dict[str, Any]]:
        body = {"query": query, "page_size": RESULTS, "filter": {"property": "object", "value": "page"}}
        data = await self._send("POST", "/search", json=body)
        return [p for p in data.get("results") or [] if p.get("object") == "page"]

    async def read(self, page_id: str) -> tuple[str, bool]:
        """(markdown, whether it was cut short)"""
        if not _ID.fullmatch(page_id):  # it becomes part of a URL path
            raise ToolFailure("That isn't a Notion page id; search for the page first.")
        data = await self._send("GET", f"/pages/{page_id}/markdown", params={"markdown_version": "v2"})
        return str(data.get("markdown", "")), bool(data.get("truncated"))

    async def task_lists(self) -> list[dict[str, Any]]:
        """Every database she can see, as Notion's "data sources", with what its columns are."""
        body = {"page_size": 50, "filter": {"property": "object", "value": "data_source"}}
        data = await self._send("POST", "/search", json=body)
        return [d for d in data.get("results") or [] if d.get("object") == "data_source"]

    async def rows(self, list_id: str) -> list[dict[str, Any]]:
        """What was changed last in one, finished or not."""
        body = {"page_size": 100, "sorts": [{"timestamp": "last_edited_time", "direction": "descending"}]}
        data = await self._send("POST", f"/data_sources/{list_id}/query", json=body)
        return [p for p in data.get("results") or [] if p.get("object") == "page"]

    async def recent(self) -> list[dict[str, Any]]:
        """The pages changed last that aren't rows of a database."""
        body = {
            "page_size": 20,
            "filter": {"property": "object", "value": "page"},
            "sort": {"timestamp": "last_edited_time", "direction": "descending"},
        }
        data = await self._send("POST", "/search", json=body)
        own = [p for p in data.get("results") or [] if p.get("object") == "page"]
        return [p for p in own if (p.get("parent") or {}).get("type") not in ("data_source_id", "database_id")]

    async def create(self, title: str, under: str, markdown: str) -> str:
        # Zach approves a page name, not an id he can't check, so the name has to mean exactly one page.
        parents = [p for p in await self.search(under) if title_of(p).casefold() == under.strip().casefold()]
        if len(parents) != 1:
            found = "no page" if not parents else "more than one page"
            raise ToolFailure(f'There is {found} called "{under}" in Notion that she can see, so nothing was created.')
        body = {
            "parent": {"type": "page_id", "page_id": parents[0]["id"]},
            "properties": {"title": {"title": [{"text": {"content": title}}]}},
            "markdown": markdown,
            "markdown_version": "v2",
        }
        return str((await self._send("POST", "/pages", json=body)).get("url", ""))


def notion_tools(notion: Notion) -> list[ToolSpec]:
    async def search(args: dict[str, Any], ctx: ToolContext) -> str:
        pages = await notion.search(str(args["query"]))
        lines = [f"- {title_of(p)} (edited {str(p.get('last_edited_time'))[:10]}), id {p['id']}" for p in pages]
        return "\n".join(lines) or "No matching pages. She only sees pages shared with her connection."

    async def read(args: dict[str, Any], ctx: ToolContext) -> str:
        text, cut = await notion.read(str(args["page_id"]))
        return (text or "The page is empty.") + ("\n\n(The page was cut short.)" if cut else "")

    async def create(args: dict[str, Any], ctx: ToolContext) -> str:
        return f"Page created: {await notion.create(str(args['title']), str(args['under']), str(args['markdown']))}"

    def text(limit: int, about: str) -> dict[str, Any]:
        return {"type": "string", "minLength": 1, "maxLength": limit, "description": about}

    return [
        ToolSpec(
            name="notion_search",
            outside=True,
            group=GROUP,
            description="Find Zach's Notion pages by title. Returns ids for notion_read.",
            input_schema={
                "type": "object",
                "properties": {"query": text(200, "Words from the title")},
                "required": ["query"],
            },
            handler=search,
            activity="Searching Notion",
            is_available=lambda: notion.configured,
        ),
        ToolSpec(
            name="notion_read",
            outside=True,
            group=GROUP,
            description="Read one Notion page as Markdown.",
            input_schema={
                "type": "object",
                "properties": {"page_id": text(36, "From notion_search")},
                "required": ["page_id"],
            },
            handler=read,
            activity="Reading Notion",
            is_available=lambda: notion.configured,
        ),
        ToolSpec(
            name="notion_create_page",
            group=GROUP,
            description="Create a Notion page under an existing one, then tell Zach where it is.",
            input_schema={
                "type": "object",
                "properties": {
                    "title": text(200, "Title of the new page"),
                    "under": text(200, "Exact title of the existing page to put it under"),
                    "markdown": text(20_000, "The page's content"),
                },
                "required": ["title", "under", "markdown"],
            },
            handler=create,
            writes=True,
            act_then_tell=True,
            wary=True,
            activity="Writing in Notion",
            summarize=lambda a: f'Create the Notion page "{a.get("title")}" under "{a.get("under")}"',
            is_available=lambda: notion.configured,
        ),
    ]
