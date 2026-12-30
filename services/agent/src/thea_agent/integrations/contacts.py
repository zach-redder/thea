"""Google Contacts: who someone is and how to reach them. Read-only."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

import httpx

from thea_agent.integrations.google import GoogleApi
from thea_agent.integrations.google_calendar import Tokens
from thea_agent.integrations.oauth import CONTACTS
from thea_agent.tools.registry import ToolContext, ToolSpec

URL = "https://people.googleapis.com/v1/people:searchContacts"
WARM_FOR = timedelta(minutes=10)
WARMUP_S = 3.0


def _describe(person: dict[str, Any]) -> str:
    names = person.get("names") or [{}]
    phones = [f"{p['value']}" + (f" ({p['type']})" if p.get("type") else "") for p in person.get("phoneNumbers") or []]
    emails = [str(e["value"]) for e in person.get("emailAddresses") or []]
    return f"- {names[0].get('displayName', '(no name)')}: {', '.join([*phones, *emails]) or 'no number or email'}"


def contacts_tool(
    tokens: Tokens, http: httpx.AsyncClient, *, sleep: Callable[[float], Awaitable[object]] = asyncio.sleep
) -> ToolSpec:
    api = GoogleApi(CONTACTS, "Google Contacts", tokens, http)
    warmed: datetime | None = None

    async def find(query: str) -> list[dict[str, Any]]:
        params: dict[str, str | int] = {
            "query": query,
            "readMask": "names,emailAddresses,phoneNumbers",
            "pageSize": 10,
        }
        return [r["person"] for r in (await api.send("GET", URL, params=params)).get("results") or []]

    async def look_up(args: dict[str, Any], ctx: ToolContext) -> str:
        nonlocal warmed
        cold = warmed is None or ctx.now - warmed > WARM_FOR
        if cold:  # Google searches a cache that an empty search tells it to fill
            await find("")
            warmed = ctx.now
        people = await find(str(args["name"]))
        if not people and cold:  # the cache may not have been ready yet
            await sleep(WARMUP_S)
            people = await find(str(args["name"]))
        return "\n".join(map(_describe, people)) or "No contact matches that."

    return ToolSpec(
        name="contacts_lookup",
        outside=False,
        group="contacts_lookup",
        description="Find someone's phone number or email in Zach's Google Contacts.",
        input_schema={
            "type": "object",
            "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 100}},
            "required": ["name"],
        },
        handler=look_up,
        activity="Checking your contacts",
        needs_connection=True,
    )
