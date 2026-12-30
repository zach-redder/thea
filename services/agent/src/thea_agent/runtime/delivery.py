"""How she says a sentence. She may begin one with [dry], [warm], [soft] or [quick] when she speaks out loud.

It's for her voice only, so it's taken out of the words before anyone reads, keeps or remembers them. Other square
brackets are ordinary text, and `speakable` keeps those from being read as directions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import get_args

from thea_agent.llm.claude_client import TextDelta
from thea_contracts import Delivery

_NAMES: tuple[Delivery, ...] = get_args(Delivery)
_TONE = re.compile(rf"\[({'|'.join(_NAMES)})\] ?")
_OPENINGS = {f"[{name}] "[:n] for name in _NAMES for n in range(1, len(name) + 3)}


@dataclass(frozen=True)
class Tone:
    """The next sentence is said like this."""

    name: Delivery


def untoned(text: str) -> str:
    return _TONE.sub("", text)


class Tones:
    """Splits what streams in into words and directions."""

    def __init__(self) -> None:
        self._held = ""

    def feed(self, text: str) -> list[TextDelta | Tone]:
        self._held += text
        out: list[TextDelta | Tone] = []
        while (at := self._held.find("[")) >= 0:
            if at:
                out.append(TextDelta(self._held[:at]))
                self._held = self._held[at:]
            if self._held in _OPENINGS:
                return out  # more of it may be on its way
            if found := _TONE.match(self._held):
                out.append(Tone(next(name for name in _NAMES if name == found[1])))
                self._held = self._held[found.end() :]
            else:
                out.append(TextDelta("["))
                self._held = self._held[1:]
        return [*out, *self.rest()]

    def rest(self) -> list[TextDelta | Tone]:
        held, self._held = self._held, ""
        if found := _TONE.fullmatch(held):
            return [Tone(next(name for name in _NAMES if name == found[1]))]
        return [TextDelta(held)] if held else []
