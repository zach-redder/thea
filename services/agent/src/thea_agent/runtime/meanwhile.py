"""What she says while something she's looking up takes a moment: what it is, and nothing else (ADR 0034).

There is no "hmm" and no "on it". Said by rule, at the start of every other answer, they sounded like a machine being
taught to sound human. Thinking is quiet; the orb shows it. What she does say comes from herself, or from here when
she went to look something up without a word.
"""

from __future__ import annotations

# Only for looking something up. What she simply does, she says when it's done.
_LOOKUPS = {
    "Checking": "check",
    "Looking": "look",
    "Searching": "search",
    "Reading": "read",
    "Thinking": "think",
}


def meanwhile(doing: str) -> str | None:
    """From what the screen says while it runs: "Checking your calendar"."""
    first, _, rest = doing.partition(" ")
    if first not in _LOOKUPS or not rest:
        return None
    for article in ("an ", "a "):  # it's clear by now which one
        if rest.startswith(article):
            rest = f"the {rest.removeprefix(article)}"
    return f"Let me {_LOOKUPS[first]} {rest}."
