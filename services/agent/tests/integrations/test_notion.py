"""Notion: search, read, and creating pages with approval. Mocked."""

import json
from typing import Any

import pytest
from connector_fakes import CTX, FakeService, by_name

from thea_agent.integrations.notion import Notion, notion_tools
from thea_agent.tools.registry import ToolFailure

ID = "b55c9c91-384d-452b-81db-d1ef79372b75"


def found(title: str, page_id: str = ID) -> dict[str, Any]:
    return {
        "object": "page",
        "id": page_id,
        "url": "https://www.notion.so/x",
        "last_edited_time": "2026-12-20T10:00:00.000Z",
        "properties": {"Name": {"type": "title", "title": [{"plain_text": title}]}},
    }


def tools(fake: FakeService) -> dict[str, Any]:
    return by_name(notion_tools(Notion("t", fake.http)))


async def test_search_and_read() -> None:
    fake = FakeService(
        {
            "POST /v1/search": {"results": [found("Trip plan")]},
            f"GET /v1/pages/{ID}/markdown": {"markdown": "# Day 1", "truncated": True},
        }
    )
    listing = await tools(fake)["notion_search"].handler({"query": "trip"}, CTX)
    assert "Trip plan" in listing and ID in listing
    text = await tools(fake)["notion_read"].handler({"page_id": ID}, CTX)
    assert "# Day 1" in text and "cut short" in text
    assert fake.seen[1].url.params["markdown_version"] == "v2" and fake.seen[1].headers["Notion-Version"]


async def test_creating_puts_the_page_under_the_one_he_approved_by_name() -> None:
    fake = FakeService(
        {
            "POST /v1/search": {"results": [found("Trips archive", "0" * 32), found("Trips")]},
            "POST /v1/pages": {"url": "https://www.notion.so/new"},
        }
    )
    create = tools(fake)["notion_create_page"]
    args = {"title": "Packing", "under": "trips", "markdown": "- socks"}
    assert create.requires_confirm(None) and create.summarize(args) == 'Create the Notion page "Packing" under "trips"'
    assert "notion.so/new" in await create.handler(args, CTX)
    body = json.loads(fake.seen[-1].content)
    assert body["parent"] == {"type": "page_id", "page_id": ID} and body["markdown"] == "- socks"


@pytest.mark.parametrize("titles", [[], ["Trips", "Trips"]])
async def test_an_unclear_parent_creates_nothing(titles: list[str]) -> None:
    fake = FakeService({"POST /v1/search": {"results": [found(t) for t in titles]}})
    with pytest.raises(ToolFailure, match="Trips"):
        await tools(fake)["notion_create_page"].handler({"title": "x", "under": "Trips", "markdown": "y"}, CTX)
    assert len(fake.seen) == 1


async def test_page_ids_cannot_reach_other_endpoints() -> None:
    fake = FakeService({})
    with pytest.raises(ToolFailure, match="page id"):
        await tools(fake)["notion_read"].handler({"page_id": "../users/me"}, CTX)
    assert fake.seen == []
