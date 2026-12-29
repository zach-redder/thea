"""Gmail: find and read email, spot packages, draft, and send once Zach says yes.

Email is the easiest way for a stranger to put words in front of her, so everything read here is fenced
data, and sending always asks: the card shows exactly who gets it and what it says.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Any

import httpx

from thea_agent.integrations.google import GoogleApi
from thea_agent.integrations.google_calendar import Tokens
from thea_agent.integrations.mail import SEND_PROPERTIES, describe, local_time, recipients
from thea_agent.integrations.oauth import GMAIL
from thea_agent.integrations.web import decode_text, html_to_text
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

API = "https://gmail.googleapis.com/gmail/v1/users/me"
GROUP = "email_search_and_draft"
RESULTS = 10
MAX_BODY_CHARS = 500_000
_ID = re.compile(r"[0-9a-zA-Z]{1,64}")
_MESSAGE_ID = re.compile(r"<[^<>\s]+>")

_TRACKING = re.compile(
    r"\b(?:(?P<UPS>1Z[0-9A-Z]{16})|(?P<USPS>9[1-5]\d{2}(?: ?\d{4}){4} ?\d{2})|(?P<Amazon>TBA\d{12}))\b"
)
SHIPPING = '{subject:shipped subject:shipping subject:tracking subject:delivered subject:delivery subject:"on its way"}'


def find_tracking(text: str) -> list[str]:
    """Numbers whose format gives the carrier away. FedEx's are plain digits, too easily an order number."""
    found = [f"{m.lastgroup} {m.group().replace(' ', '')}" for m in _TRACKING.finditer(text)]
    return list(dict.fromkeys(found))


def _headers(part: dict[str, Any]) -> dict[str, str]:
    return {str(h["name"]).lower(): str(h["value"]) for h in part.get("headers") or []}


def _decode(part: dict[str, Any]) -> str:
    data = str((part.get("body") or {}).get("data") or "")
    try:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (binascii.Error, ValueError):
        return ""
    charset = re.search(r'charset="?([\w.:-]+)', _headers(part).get("content-type", ""), re.IGNORECASE)
    return decode_text(raw, charset.group(1) if charset else None)


def _body(payload: dict[str, Any]) -> tuple[str, list[str]]:
    """(text, attachment names). Prefers the plain-text version over the HTML one."""
    texts: dict[str, list[str]] = {"text/plain": [], "text/html": []}
    files: list[str] = []
    waiting = [payload]
    while waiting:
        part = waiting.pop(0)
        if part.get("filename"):
            files.append(str(part["filename"]))
        elif part.get("mimeType") in texts:
            texts[part["mimeType"]].append(_decode(part))
        waiting = [*(part.get("parts") or []), *waiting]
    plain = "\n".join(texts["text/plain"]).strip()
    return plain or html_to_text("\n".join(texts["text/html"])[:MAX_BODY_CHARS])[1], files


def serialize(mail: EmailMessage, approved: list[str]) -> bytes:
    """The bytes to send, once reading them back gives exactly the recipients on the approval card."""
    raw = mail.as_bytes()
    parsed = message_from_bytes(raw, policy=policy.default)
    sent_to = [a.addr_spec for name in ("to", "cc", "bcc") for h in parsed.get_all(name, []) for a in h.addresses]
    if sent_to != approved:
        raise ToolFailure("The recipients didn't come out as approved, so nothing was sent.")
    return raw


_NOBODY = re.compile(r"no.?reply|do.?not.?reply|notifications?@|mailer|bounce|newsletter|support@|info@", re.I)


@dataclass(frozen=True)
class Letter:
    """An email a person wrote, so one that may want an answer."""

    id: str
    name: str  # one word, letters only: it's said out loud
    address: str
    subject: str
    text: str


def letter(message: dict[str, Any]) -> Letter | None:
    """None: a machine sent it, a list did, or answers go somewhere else than to whoever wrote."""
    headers = _headers(message.get("payload") or {})
    name, address = parseaddr(headers.get("from", ""))
    answer_to = parseaddr(headers.get("reply-to", ""))[1] or address
    automatic = headers.get("auto-submitted", "no").lower() != "no" or "precedence" in headers
    if automatic or any(h in headers for h in ("list-unsubscribe", "list-id", "feedback-id")):
        return None
    if not address or _NOBODY.search(address) or answer_to.casefold() != address.casefold():
        return None
    word = re.search(r"[^\W\d_]{2,20}", name)
    text, _ = _body(message.get("payload") or {})
    subject = " ".join(headers.get("subject", "").split())[:250]
    return Letter(str(message["id"]), word.group() if word else "", address, subject, text)


def gist(message: dict[str, Any]) -> str:
    """Who wrote what, for reading; also what a machine sent."""
    headers = _headers(message.get("payload") or {})
    text, _ = _body(message.get("payload") or {})
    return f"From: {headers.get('from', '')}\nSubject: {headers.get('subject', '')}\n\n{text}"


class Gmail:
    def __init__(self, tokens: Tokens, http: httpx.AsyncClient) -> None:
        self._api = GoogleApi(GMAIL, "Gmail", tokens, http)

    async def message(self, message_id: str, *, full: bool) -> dict[str, Any]:
        if not _ID.fullmatch(message_id):  # it becomes part of a URL path
            raise ToolFailure("That isn't an email id; search for the email first.")
        params: dict[str, Any] = {"format": "full" if full else "metadata"}
        if not full:
            params["metadataHeaders"] = ["From", "Subject", "Message-ID", "References"]
        data: dict[str, Any] = await self._api.send("GET", f"{API}/messages/{message_id}", params=params)
        return data

    async def search(self, query: str, *, full: bool = False) -> list[dict[str, Any]]:
        data = await self._api.send("GET", f"{API}/messages", params={"q": query, "maxResults": RESULTS})
        ids = [str(m["id"]) for m in data.get("messages") or []]
        return list(await asyncio.gather(*(self.message(i, full=full) for i in ids)))

    async def _compose(self, args: dict[str, Any]) -> dict[str, Any]:
        mail = EmailMessage(policy=policy.SMTP)
        to = recipients(args)
        mail["To"] = ", ".join(to)
        mail["Subject"] = str(args["subject"])
        mail.set_content(str(args["body"]))
        message: dict[str, Any] = {}
        if args.get("reply_to_id"):
            original = await self.message(str(args["reply_to_id"]), full=False)
            headers = _headers(original.get("payload") or {})
            message["threadId"] = original["threadId"]
            if answered := _MESSAGE_ID.search(headers.get("message-id", "")):
                earlier = _MESSAGE_ID.findall(headers.get("references", ""))[-20:]
                mail["In-Reply-To"] = answered.group()
                mail["References"] = " ".join([*earlier, answered.group()])
        return {**message, "raw": base64.urlsafe_b64encode(serialize(mail, to)).decode()}

    async def draft(self, args: dict[str, Any]) -> None:
        await self._api.send("POST", f"{API}/drafts", json={"message": await self._compose(args)})

    async def send(self, args: dict[str, Any]) -> None:
        await self._api.send("POST", f"{API}/messages/send", json=await self._compose(args))


def _line(message: dict[str, Any], timezone: str | None) -> str:
    headers = _headers(message.get("payload") or {})
    when = local_time(datetime.fromtimestamp(int(message.get("internalDate") or 0) / 1000, UTC), timezone)
    unread = ", unread" if "UNREAD" in (message.get("labelIds") or []) else ""
    return f"{headers.get('subject') or '(no subject)'}, from {headers.get('from', 'unknown')}, {when}{unread}"


def gmail_tools(tokens: Tokens, http: httpx.AsyncClient) -> list[ToolSpec]:
    gmail = Gmail(tokens, http)

    async def search(args: dict[str, Any], ctx: ToolContext) -> str:
        found = await gmail.search(str(args["query"]))
        lines = [f"- {_line(m, ctx.timezone)}, id {m['id']}\n  {m.get('snippet', '')}" for m in found]
        return "\n".join(lines) or "No matching email."

    async def read(args: dict[str, Any], ctx: ToolContext) -> str:
        message = await gmail.message(str(args["message_id"]), full=True)
        text, files = await asyncio.to_thread(_body, message.get("payload") or {})
        attached = f"\nAttachments (can't be opened): {', '.join(files)}" if files else ""
        return f"{_line(message, ctx.timezone)}{attached}\n\n{text or '(no text)'}"

    async def track(args: dict[str, Any], ctx: ToolContext) -> str:
        store = re.sub(r"[^\w .&-]", "", str(args.get("store") or "")).strip()
        query = f"newer_than:{int(args.get('days') or 14)}d {SHIPPING}" + (f" from:({store})" if store else "")
        lines = []
        for message in await gmail.search(query, full=True):
            text, _ = await asyncio.to_thread(_body, message.get("payload") or {})
            numbers = find_tracking(text)
            tracking = f"\n  Tracking: {', '.join(numbers)}" if numbers else ""
            lines.append(
                f"- {_line(message, ctx.timezone)}, id {message['id']}\n  {message.get('snippet', '')}{tracking}"
            )
        return "\n".join(lines) or "No shipping emails in that time."

    async def draft(args: dict[str, Any], ctx: ToolContext) -> str:
        await gmail.draft(args)
        return "Saved in Gmail's drafts. It hasn't been sent."

    async def send(args: dict[str, Any], ctx: ToolContext) -> str:
        await gmail.send(args)
        return "Sent."

    message_id = {"type": "string", "minLength": 1, "maxLength": 64, "description": "From email_search"}
    compose = {
        "type": "object",
        "properties": {**SEND_PROPERTIES, "reply_to_id": {**message_id, "description": "The email id this answers"}},
        "required": ["to", "subject", "body"],
    }
    return [
        ToolSpec(
            name="email_search",
            outside=True,
            group=GROUP,
            description="Search Zach's Gmail. Returns ids for email_read.",
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 300,
                        "description": "Gmail search syntax: from:sam is:unread newer_than:7d subject:lunch",
                    }
                },
                "required": ["query"],
            },
            handler=search,
            activity="Searching your email",
            needs_connection=True,
        ),
        ToolSpec(
            name="email_read",
            outside=True,
            group=GROUP,
            description="Read one email from Zach's Gmail.",
            input_schema={"type": "object", "properties": {"message_id": message_id}, "required": ["message_id"]},
            handler=read,
            activity="Reading an email",
            needs_connection=True,
        ),
        ToolSpec(
            name="track_packages",
            outside=True,
            group=GROUP,
            description="Zach's orders and packages, from shipping emails in Gmail (Amazon included).",
            input_schema={
                "type": "object",
                "properties": {
                    "store": {"type": "string", "maxLength": 60, "description": "Only this store or carrier"},
                    "days": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 90,
                        "description": "Default 14",
                    },
                },
            },
            handler=track,
            activity="Looking for your packages",
            needs_connection=True,
        ),
        ToolSpec(
            name="email_draft",
            group=GROUP,
            description="Save a draft in Zach's Gmail for him to finish or send himself.",
            input_schema=compose,
            handler=draft,
            writes=True,
            wary=True,
            act_then_tell=True,
            activity="Drafting an email",
            summarize=lambda a: describe("Draft", a),
            needs_connection=True,
        ),
        ToolSpec(
            name="email_send",
            group=GROUP,
            description="Send an email from Zach's Gmail. He sees the recipients and exact text, and approves first.",
            input_schema=compose,
            handler=send,
            writes=True,
            activity="Sending an email",
            summarize=lambda a: describe("Send", a),
            needs_connection=True,
        ),
    ]
