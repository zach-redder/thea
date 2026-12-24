"""What Gmail and Outlook share: who may be written to, and how a message is described on the approval card."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from thea_agent.tools.registry import ToolFailure

# ASCII only, without "=" or "?": an encoded word (=?utf-8?q?...?=) can turn into extra recipients in the header.
_ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&*+/^_`{|}~-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")

SEND_PROPERTIES: dict[str, Any] = {
    "to": {
        "type": "array",
        "items": {"type": "string", "maxLength": 254},
        "minItems": 1,
        "maxItems": 10,
        "description": "Plain addresses (sam@example.com). Never guess one; look it up or ask.",
    },
    "subject": {"type": "string", "minLength": 1, "maxLength": 300, "pattern": r"^[^\r\n]*$"},
    "body": {"type": "string", "minLength": 1, "maxLength": 20_000, "description": "Plain text, in Zach's voice."},
}


def recipients(args: dict[str, Any]) -> list[str]:
    """The card shows `to` as written, so each entry must be one bare address and nothing that hides another."""
    found = [str(a) for a in args["to"]]
    if not all(_ADDRESS.fullmatch(a) for a in found):
        raise ToolFailure("Each recipient has to be one plain email address, like sam@example.com.")
    return found


def describe(verb: str, args: dict[str, Any]) -> str:
    return f'{verb} an email to {", ".join(map(str, args["to"]))}: "{args["subject"]}"'


def local_time(moment: datetime, timezone: str | None) -> str:
    local = moment.astimezone(ZoneInfo(timezone or "UTC"))
    return f"{local:%a} {local.day} {local:%b} {local.year} {local:%H:%M}"
