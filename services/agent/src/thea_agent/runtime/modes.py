"""The words that switch her mode, matched in code so they work without the model (docs/modes-and-commands.md).

The whole message has to be the command: "remind me to go to sleep" is not one.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.runtime.reflexes import plain
from thea_agent.tools.registry import ToolContext, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import mode_repo
from thea_db.repositories.mode_repo import ACTIVE, ASLEEP, OFF, PRIVATE

_ENTER = (
    r"(?:(?:switch|change|go|turn|set|put)(?: (?:yourself|it|your mode))? (?:back )?(?:in|on)?to "
    r"|go in |put yourself in "
    r"|turn on |enter |start )?"
)
_LEAVE = r"(?:turn off |switch off |leave |exit |end |stop )"
_COMMANDS = {
    ASLEEP: rf"(?:go (?:back )?to sleep|(?:put yourself|go) (?:back )?to sleep|{_ENTER}(?:sleep|asleep) mode)",
    PRIVATE: rf"(?:go private|{_ENTER}(?:private|privacy) mode(?: on)?)",
    ACTIVE: (
        rf"(?:wake up|(?:go )?back to normal|{_ENTER}(?:normal|active|awake) mode|(?:private|privacy|sleep) mode off"
        rf"|{_LEAVE}(?:private|privacy|sleep) mode|turn yourself (?:back )?on)"
    ),
    OFF: rf"(?:{_ENTER}off mode|shut (?:yourself )?down|(?:turn|switch|shut) yourself off|power (?:yourself )?down)",
}
_RISING = re.compile(r"(?:good )?morning|i'm (?:up|awake)|rise and shine")

REPLIES = {
    ACTIVE: "I'm here.",
    PRIVATE: "Private. I won't remember any of this.",
    ASLEEP: "Going quiet. Say wake up when you want me.",
    OFF: "Switching off. I won't hear you now, so tap me in the app to bring me back.",
}
OFF_REPLY = "I'm switched off. Type wake up, or turn me on in the app."


def wanted(said: str, now: str | None = None) -> str | None:
    """The mode this asks for. `now`: her mode, since a good morning only wakes her if she's asleep."""
    words = plain(said.replace("\u2019", "'"))
    for mode, pattern in _COMMANDS.items():
        if re.fullmatch(pattern, words):
            return mode
    return ACTIVE if now == ASLEEP and _RISING.fullmatch(words) else None


def mode_tool(
    factory: sessionmaker[Session], switched: Callable[[str, str], Awaitable[None]], clock: Callable[[], datetime]
) -> ToolSpec:
    """For when he says it in his own words. Off isn't here: it closes her ears, so that takes the exact words."""

    async def switch(args: dict[str, Any], ctx: ToolContext) -> str:
        mode = args["mode"]

        def save() -> bool:
            with transaction(factory) as session:
                return mode_repo.switch(session, mode, at=clock(), by="thea")

        ctx.went_private = mode == PRIVATE  # before it's saved, so being cut off halfway leaves nothing behind
        if await asyncio.to_thread(save):
            await switched(mode, "thea")
        else:
            ctx.went_private = False  # it already was
        return "Switched."

    return ToolSpec(
        name="mode_switch",
        group="herself",
        description=(
            "Switch your own mode when he asks for it in his own words. asleep: you stay quiet until he wakes you "
            '("take a break", "get some rest"). private: nothing is remembered. active: back to normal. To be '
            'switched off completely he has to say "shut down" or use the app.'
        ),
        input_schema={
            "type": "object",
            "properties": {"mode": {"type": "string", "enum": [ACTIVE, ASLEEP, PRIVATE]}},
            "required": ["mode"],
        },
        handler=switch,
        writes=True,
        act_then_tell=True,
        wary=True,
        activity="Switching mode",
    )
