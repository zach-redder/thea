"""Outlook (Microsoft 365 or a personal account): read mail and the calendar, send once Zach says yes."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from thea_agent.integrations.google_calendar import MAX_EVENTS, READ_SCHEMA, Event, Tokens, day_window, render_events
from thea_agent.integrations.http import call
from thea_agent.integrations.mail import SEND_PROPERTIES, describe, local_time, recipients
from thea_agent.integrations.oauth import OUTLOOK
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

API = "https://graph.microsoft.com/v1.0/me"
GROUP = "outlook_manage"
RESULTS = 10
_ID = re.compile(r"[\w=+-]{1,512}")
DENIED = "Microsoft refused that; Zach may need to reconnect Outlook in Settings."


def _event(item: dict[str, Any]) -> Event:
    # Times come back in UTC unless asked otherwise, with more decimals than Python keeps.
    start, end = (datetime.fromisoformat(str(item[k]["dateTime"])[:19]).replace(tzinfo=UTC) for k in ("start", "end"))
    span: tuple[datetime | date, datetime | date] = (start, end)
    if item.get("isAllDay"):
        span = (start.date(), max(end.date(), start.date() + timedelta(days=1)))
    return Event(
        title=str(item.get("subject") or "(no title)"),
        start=span[0],
        end=span[1],
        location=(item.get("location") or {}).get("displayName") or None,
        declined=(item.get("responseStatus") or {}).get("response") == "declined",
        free=item.get("showAs") == "free",
    )


def _line(message: dict[str, Any], timezone: str | None) -> str:
    sender = (message.get("from") or {}).get("emailAddress") or {}
    when = local_time(datetime.fromisoformat(str(message["receivedDateTime"]).replace("Z", "+00:00")), timezone)
    unread = "" if message.get("isRead", True) else ", unread"
    subject = message.get("subject") or "(no subject)"
    return f"{subject}, from {sender.get('name', '')} <{sender.get('address', 'unknown')}>, {when}{unread}"


def outlook_tools(tokens: Tokens, http: httpx.AsyncClient) -> list[ToolSpec]:
    async def graph(method: str, path: str, **kwargs: Any) -> Any:
        headers = {
            "Authorization": f"Bearer {await tokens.access_token(OUTLOOK)}",
            "Prefer": 'outlook.body-content-type="text"',
        }
        return await call(http, "Outlook", method, f"{API}{path}", denied=DENIED, headers=headers, **kwargs)

    async def search(args: dict[str, Any], ctx: ToolContext) -> str:
        words = re.sub(r'["\\]', " ", str(args["query"]))  # the search goes inside quotes
        params = {
            "$search": f'"{words}"',
            "$select": "id,subject,from,receivedDateTime,isRead,bodyPreview",
            "$top": RESULTS,
        }
        found = (await graph("GET", "/messages", params=params)).get("value") or []
        lines = [f"- {_line(m, ctx.timezone)}, id {m['id']}\n  {m.get('bodyPreview', '')}" for m in found]
        return "\n".join(lines) or "No matching email."

    async def read(args: dict[str, Any], ctx: ToolContext) -> str:
        message_id = str(args["message_id"])
        if not _ID.fullmatch(message_id):  # it becomes part of a URL path
            raise ToolFailure("That isn't an email id; search for the email first.")
        params = {"$select": "id,subject,from,receivedDateTime,isRead,body"}
        message = await graph("GET", f"/messages/{message_id}", params=params)
        return f"{_line(message, ctx.timezone)}\n\n{(message.get('body') or {}).get('content') or '(no text)'}"

    async def events(args: dict[str, Any], ctx: ToolContext) -> str:
        first, days, tz, begin, until = day_window(args, ctx)
        params = {
            "startDateTime": begin.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "endDateTime": until.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "$orderby": "start/dateTime",
            "$top": MAX_EVENTS + 1,
            "$select": "subject,start,end,isAllDay,isCancelled,location,responseStatus,showAs",
        }
        found = (await graph("GET", "/calendarView", params=params)).get("value") or []
        words = str(args.get("query") or "").casefold()
        shown = [_event(i) for i in found if not i.get("isCancelled")]
        return render_events([e for e in shown if words in e.title.casefold()], first, days, tz)

    async def send(args: dict[str, Any], ctx: ToolContext) -> str:
        message = {
            "subject": args["subject"],
            "body": {"contentType": "Text", "content": args["body"]},
            "toRecipients": [{"emailAddress": {"address": a}} for a in recipients(args)],
        }
        await graph("POST", "/sendMail", json={"message": message})
        return "Sent."

    def text(limit: int, about: str) -> dict[str, Any]:
        return {"type": "string", "minLength": 1, "maxLength": limit, "description": about}

    return [
        ToolSpec(
            name="outlook_search",
            outside=True,
            group=GROUP,
            description="Search Zach's Outlook mail. Returns ids for outlook_read.",
            input_schema={
                "type": "object",
                "properties": {"query": text(300, "Words to find, or from:sam, subject:budget")},
                "required": ["query"],
            },
            handler=search,
            activity="Searching Outlook",
            needs_connection=True,
        ),
        ToolSpec(
            name="outlook_read",
            outside=True,
            group=GROUP,
            description="Read one email from Zach's Outlook.",
            input_schema={
                "type": "object",
                "properties": {"message_id": text(512, "From outlook_search")},
                "required": ["message_id"],
            },
            handler=read,
            activity="Reading an email",
            needs_connection=True,
        ),
        ToolSpec(
            name="outlook_events",
            outside=True,
            group=GROUP,
            description="What's on Zach's Outlook calendar for a day or range of days.",
            input_schema=READ_SCHEMA,
            handler=events,
            activity="Checking your Outlook calendar",
            needs_connection=True,
        ),
        ToolSpec(
            name="outlook_send",
            group=GROUP,
            description="Send an email from Zach's Outlook. He sees the recipients and exact text, and approves first.",
            input_schema={"type": "object", "properties": SEND_PROPERTIES, "required": ["to", "subject", "body"]},
            handler=send,
            writes=True,
            activity="Sending an email",
            summarize=lambda a: describe("Send", a),
            needs_connection=True,
        ),
    ]
