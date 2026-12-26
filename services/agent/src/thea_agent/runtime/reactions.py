"""The sound she makes while she's still thinking, so a request never falls into silence.

Decided from the words alone: it has to come before any model has answered. The voice service keeps each one once
it's made, so they cost nothing.
"""

from __future__ import annotations

import random
import re

from thea_agent.runtime.intent_router import asks_for_action

DOING = ("On it.", "Mm-hm.", "Right.")
THINKING = ("Let's see.", "Hmm.")

_QUESTION = re.compile(
    r"^(?:(?:ok(?:ay)?|so|and|hey|thea|wait|well)\W+)*(?:what|who|when|where|why|how|which|is|are|am|was|were|do|does"
    r"|did|have|has|should|will)\b",
    re.IGNORECASE,
)


class Reactions:
    def __init__(self) -> None:
        self._last = ""

    def to(self, words: str) -> str | None:
        """None: just chatting, where a "Hmm" would be odd."""
        words = words.strip()
        if _QUESTION.match(words):
            fitting: tuple[str, ...] = THINKING
        elif asks_for_action(words):
            fitting = DOING
        else:
            return None
        self._last = random.choice([r for r in fitting if r != self._last])  # noqa: S311
        return self._last
