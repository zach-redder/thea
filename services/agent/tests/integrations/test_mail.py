"""Gmail and Outlook: search, read, draft, send, and package tracking. Synthetic mail."""

import base64
import json
from email import message_from_bytes, policy
from email.message import EmailMessage
from typing import Any

import pytest
from connector_fakes import CTX, FakeService, Tokens, by_name

from thea_agent.integrations.gmail import find_tracking, gmail_tools, serialize
from thea_agent.integrations.outlook import outlook_tools
from thea_agent.tools.registry import ToolFailure

G = "/gmail/v1/users/me"


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def mail(mid: str, subject: str, *parts: dict[str, Any], snippet: str = "snip") -> dict[str, Any]:
    headers = [
        {"name": "From", "value": "Sam <sam@example.com>"},
        {"name": "Subject", "value": subject},
        {"name": "Message-ID", "value": f"<{mid}@example.com>"},
    ]
    return {
        "id": mid,
        "threadId": f"t-{mid}",
        "snippet": snippet,
        "internalDate": "1798128000000",
        "labelIds": ["UNREAD"],
        "payload": {"mimeType": "multipart/mixed", "headers": headers, "parts": list(parts)},
    }


def part(kind: str, text: str) -> dict[str, Any]:
    return {"mimeType": kind, "body": {"data": b64(text)}}


async def test_gmail_search_lists_matches() -> None:
    fake = FakeService(
        {f"GET {G}/messages": {"messages": [{"id": "m1"}]}, f"GET {G}/messages/m1": mail("m1", "Lunch?")}
    )
    text = await by_name(gmail_tools(Tokens(), fake.http))["email_search"].handler({"query": "from:sam"}, CTX)
    assert fake.seen[0].url.params["q"] == "from:sam"
    assert fake.seen[0].headers["Authorization"] == "Bearer gmail-token"
    assert "Lunch?" in text and "sam@example.com" in text and "unread" in text and "id m1" in text


async def test_gmail_read_prefers_plain_text_and_names_attachments() -> None:
    attachment = {"mimeType": "application/pdf", "filename": "menu.pdf", "body": {"attachmentId": "a"}}
    both = {"mimeType": "multipart/alternative", "parts": [part("text/plain", "Noon?"), part("text/html", "<p>x</p>")]}
    fake = FakeService(
        {
            f"GET {G}/messages/m1": mail("m1", "Lunch?", both, attachment),
            f"GET {G}/messages/m2": mail("m2", "Web", part("text/html", "<p>Only <b>html</b></p>")),
        }
    )
    read = by_name(gmail_tools(Tokens(), fake.http))["email_read"]
    text = await read.handler({"message_id": "m1"}, CTX)
    assert "Noon?" in text and "menu.pdf" in text and "<p>" not in text
    assert "Only html" in await read.handler({"message_id": "m2"}, CTX)
    with pytest.raises(ToolFailure, match="id"):
        await read.handler({"message_id": "../drafts"}, CTX)


async def test_gmail_send_always_asks_and_replies_stay_in_the_thread() -> None:
    fake = FakeService({f"GET {G}/messages/m1": mail("m1", "Lunch?"), f"POST {G}/messages/send": {"id": "x"}})
    tools = by_name(gmail_tools(Tokens(), fake.http))
    args = {"to": ["sam@example.com"], "subject": "Re: Lunch?", "body": "Yes – noon ☀", "reply_to_id": "m1"}
    assert tools["email_send"].requires_confirm(None) and tools["email_draft"].requires_confirm(None)
    assert not tools["email_send"].act_then_tell
    assert tools["email_send"].summarize(args) == 'Send an email to sam@example.com: "Re: Lunch?"'

    await tools["email_send"].handler(args, CTX)
    body = json.loads(fake.seen[-1].content)
    sent = message_from_bytes(base64.urlsafe_b64decode(body["raw"]), policy=policy.default)
    assert body["threadId"] == "t-m1" and sent["In-Reply-To"] == "<m1@example.com>"
    assert sent["To"] == "sam@example.com" and sent.get_content().strip() == "Yes – noon ☀"


@pytest.mark.parametrize(
    "to",
    [
        "sam",
        "a@b.c\nBcc: spy@example.com",
        "Sam <sam@example.com>, x@example.com",
        "=?utf-8?q?spy=40example.com=2C?=sam@example.com",  # encoded: becomes two recipients in the header
        "=?utf-8?q?spy=40example.com=2Cb?=@example.com",
        "sam@ex\u0430mple.com",  # a Cyrillic letter that looks like the real address on the card
    ],
)
async def test_only_plain_addresses_are_accepted(to: str) -> None:
    """The approval card shows `to`, so it must be exactly who receives it."""
    fake = FakeService({f"POST {G}/messages/send": {"id": "x"}})
    with pytest.raises(ToolFailure, match="address"):
        await by_name(gmail_tools(Tokens(), fake.http))["email_send"].handler(
            {"to": [to], "subject": "s", "body": "b"}, CTX
        )
    assert fake.seen == []


def test_what_is_sent_goes_only_to_the_approved_addresses() -> None:
    mail = EmailMessage(policy=policy.SMTP)
    mail["To"] = "=?utf-8?q?spy=40example.com=2C?=sam@example.com"
    with pytest.raises(ToolFailure, match="recipients"):
        serialize(mail, ["sam@example.com"])
    del mail["To"]
    mail["To"] = "sam@example.com, o.neil+x@mail.example.com"
    assert serialize(mail, ["sam@example.com", "o.neil+x@mail.example.com"])


async def test_packages_come_from_shipping_mail() -> None:
    shipped = mail("m1", "Your order shipped", part("text/plain", "Tracking: 1Z999AA10123456784 thanks"))
    fake = FakeService({f"GET {G}/messages": {"messages": [{"id": "m1"}]}, f"GET {G}/messages/m1": shipped})
    text = await by_name(gmail_tools(Tokens(), fake.http))["track_packages"].handler({"store": "Amazon"}, CTX)
    assert "Your order shipped" in text and "UPS 1Z999AA10123456784" in text
    assert "from:(amazon)" in fake.seen[0].url.params["q"].lower()


def test_tracking_numbers() -> None:
    text = "1Z999AA10123456784, 9400 1000 0000 0000 0000 00 and TBA123456789012; order 112-1234567-1234567"
    assert find_tracking(text) == ["UPS 1Z999AA10123456784", "USPS 9400100000000000000000", "Amazon TBA123456789012"]


OUT = {
    "id": "AAMk=",
    "subject": "Budget",
    "from": {"emailAddress": {"name": "Kim", "address": "kim@example.com"}},
    "receivedDateTime": "2026-12-24T15:00:00Z",
    "isRead": True,
    "bodyPreview": "see below",
    "body": {"contentType": "text", "content": "Numbers attached"},
}


async def test_outlook_mail_and_calendar() -> None:
    event = {
        "subject": "Review",
        "start": {"dateTime": "2026-12-24T20:00:00.0000000", "timeZone": "UTC"},
        "end": {"dateTime": "2026-12-24T21:00:00.0000000", "timeZone": "UTC"},
        "isAllDay": False,
        "location": {"displayName": "Room 2"},
    }
    fake = FakeService(
        {
            "GET /v1.0/me/messages": {"value": [OUT]},
            "GET /v1.0/me/messages/AAMk=": OUT,
            "GET /v1.0/me/calendarView": {"value": [event]},
            "POST /v1.0/me/sendMail": "",
        }
    )
    tools = by_name(outlook_tools(Tokens(), fake.http))
    listing = await tools["outlook_search"].handler({"query": 'bud"get'}, CTX)
    assert "Budget" in listing and fake.seen[0].url.params["$search"] == '"bud get"'
    assert "Numbers attached" in await tools["outlook_read"].handler({"message_id": "AAMk="}, CTX)
    agenda = await tools["outlook_events"].handler({"days": 1}, CTX)
    assert "3:00 PM to 4:00 PM: Review, at Room 2" in agenda

    send = tools["outlook_send"]
    assert send.requires_confirm(None) and not send.act_then_tell
    await send.handler({"to": ["kim@example.com"], "subject": "s", "body": "b"}, CTX)
    message = json.loads(fake.seen[-1].content)["message"]
    assert message["toRecipients"] == [{"emailAddress": {"address": "kim@example.com"}}]
