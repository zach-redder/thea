"""How long to wait before taking someone's silence as the end of their turn, from what they said so far."""

from __future__ import annotations

import re

FINISHED_S = 0.6
UNSURE_S = 0.9
TRAILING_OFF_S = 2.0

# Nobody ends a request on these. Recognition likes to put a full stop after them all the same.
_UNFINISHED = re.compile(
    r"(?:\b(?:and|or|but|so|because|the|a|an|to|of|for|with|from|my|your|his|her|their|our|if|when|while|than|then|like"
    r"|um+|uh+|er+|i|i'm|i'd|i'll|we|can you|could you|would you|will you|do you|want you|let's|maybe|also|open|play)"
    r"|[,\u2026\-\u2013\u2014]|\.\.)\W*$",
    re.IGNORECASE,
)


def patience(words: str | None) -> float:
    """Seconds of quiet that end the turn. None: the words aren't known yet."""
    if not words:
        return UNSURE_S
    heard = words.strip()
    if heard.endswith("?"):
        return FINISHED_S
    if _UNFINISHED.search(heard):
        return TRAILING_OFF_S
    return FINISHED_S if heard[-1] in ".!\"'" else UNSURE_S
