"""The words that switch her mode, matched in code so they work without the model (docs/modes-and-commands.md).

The whole message has to be the command: "remind me to go to sleep" is not one.
"""

from __future__ import annotations

import re

from thea_agent.runtime.reflexes import plain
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
    OFF: "Switching off. You can turn me back on from the app.",
}
OFF_REPLY = "I'm switched off. Type wake up, or turn me on in the app."


def wanted(said: str, now: str | None = None) -> str | None:
    """The mode this asks for. `now`: her mode, since a good morning only wakes her if she's asleep."""
    words = plain(said.replace("\u2019", "'"))
    for mode, pattern in _COMMANDS.items():
        if re.fullmatch(pattern, words):
            return mode
    return ACTIVE if now == ASLEEP and _RISING.fullmatch(words) else None
