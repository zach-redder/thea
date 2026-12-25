"""Recognizes "Hey THEA" in a transcript (ADR 0015).

There is no separate wake-word model: speech is transcribed on this machine anyway, so her name is
looked for in the words. That needs no account or trained keyword, and the request arrives in the same
breath. Something like Porcupine could still sit in front to save the GPU work.
"""

from __future__ import annotations

import re

# How speech recognition spells her name. Real words ("tea", "the") only count inside "Hey ...".
_NAME = r"(?:the+a+h?|theia|th?ia|tiah|fia|theya)"
_HEY = re.compile(rf"\b(?:hey|hi|okay|ok|yo|hello)\b[\s,.!]*\b{_NAME}\b", re.IGNORECASE)
# Without "Hey", her name only counts as the first word before a pause and a request ("Thea, what's next?").
_CALLED = re.compile(r"^\W*thea\s*[,.!?:](?=\W*\w)", re.IGNORECASE)
_ONLY_NAME = re.compile(rf"^\W*{_NAME}\W*$", re.IGNORECASE)
_LEFTOVER = " \t,.!?:;-\u2013\u2014"


class WakePhrase:
    def __init__(self, phrase: str | None) -> None:
        """`phrase` is thea.config.wake_word; "Hey THEA" always works beside it."""
        words = re.findall(r"[^\W_]+", phrase or "")
        parts = [_NAME if w.casefold() == "thea" else re.escape(w) for w in words]
        self._custom = re.compile(r"\b" + r"\W+".join(parts) + r"\b", re.IGNORECASE) if parts else None

    def after(self, heard: str) -> str | None:
        """What was said after calling her ('' for just her name), or None if nobody called her."""
        for pattern in (self._custom, _HEY, _CALLED):
            if pattern and (match := pattern.search(heard)):
                return heard[match.end() :].strip().lstrip(_LEFTOVER)
        return None


def only_her_name(heard: str) -> bool:
    """Recognition is hinted with her name, so noise tends to come back as just that. It means nothing."""
    return bool(_ONLY_NAME.match(heard))
