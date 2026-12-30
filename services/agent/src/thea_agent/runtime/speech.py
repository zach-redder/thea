"""Turns a reply that is still being written into sentences worth saying out loud.

Pure text work: speech starts on the first finished sentence instead of waiting for the whole reply.
"""

from __future__ import annotations

import re

# A sentence ends at .!? (and any closing quote) followed by space, or at a line break.
_END = re.compile(r"[.!?][\"')\]\u201d\u2019]*(?=\s)|\n")
_ABBREVIATION = re.compile(r"(?:\b(?:mr|mrs|ms|dr|st|vs|etc|jr|sr|no|e\.g|i\.e|[ap]\.m)|\b[A-Z])\.$", re.IGNORECASE)
_FENCE = "```"
# Shorter than this and she sounds clipped, so it's said together with what follows.
MIN_CHARS = 10
# A sentence running past this breaks at its last comma, so she isn't silent while it's written.
LONG_CHARS = 140
# The first thing she says breaks sooner: nobody notices a comma, everybody notices a silence.
OPENER_CHARS = 60
_ENDED = re.compile(r"(?<!\d)[.!?][\"')\]\u201d\u2019]*\s*$")


class SentenceSplitter:
    def __init__(self) -> None:
        self._text = ""
        self._in_code = False
        self._opened = False

    def feed(self, text: str) -> list[str]:
        self._text += text
        return self._spoke(self._take(final=False))

    def flush(self) -> list[str]:
        return self._spoke(self._take(final=True))

    def settle(self) -> list[str]:
        """For when the words have stopped coming for a moment: what's pending, if it reads as finished.

        A sentence normally ends when the next one begins, which never happens for the last one before a
        lookup. "3." stays, since "5 percent" may follow.
        """
        text = self._text.strip()
        if self._in_code or len(text) < MIN_CHARS or not _ENDED.search(text) or _ABBREVIATION.search(text):
            return []
        return self.flush()

    def _spoke(self, sentences: list[str]) -> list[str]:
        self._opened = self._opened or bool(sentences)
        return sentences

    def _take(self, *, final: bool) -> list[str]:
        out: list[str] = []
        while True:
            if self._in_code:
                _, fence, rest = self._text.partition(_FENCE)
                if not fence:
                    self._text = "" if final else self._text[-2:]  # a fence may be arriving in pieces
                    return out
                self._text, self._in_code = rest, False
            before, fence, rest = self._text.partition(_FENCE)
            pieces, left = self._split(before, final=final or bool(fence))
            out += pieces
            if not fence:
                self._text = left
                return out
            self._text, self._in_code = rest, True

    def _split(self, text: str, *, final: bool) -> tuple[list[str], str]:
        out: list[str] = []
        start = 0
        for end in _END.finditer(text):
            piece = text[start : end.end()].strip()
            if len(piece) < MIN_CHARS or _ABBREVIATION.search(piece):
                continue
            out += _shorten(piece)
            start = end.end()
        rest = text[start:]
        if final:
            return [*out, *_shorten(rest.strip())] if rest.strip() else out, ""
        if (
            len(rest) > (LONG_CHARS if self._opened or out else OPENER_CHARS)
            and (cut := rest.rfind(", ", MIN_CHARS)) > 0
        ):
            return [*out, rest[: cut + 1].strip()], rest[cut + 1 :]
        return out, rest


def _shorten(piece: str) -> list[str]:
    out = []
    while len(piece) > LONG_CHARS and (cut := piece.rfind(", ", MIN_CHARS, LONG_CHARS)) > 0:
        out.append(piece[: cut + 1])
        piece = piece[cut + 1 :].strip()
    return [*out, piece]


_SPOKEN = (
    (re.compile(r"!?\[([^\]]+)\]\([^)]*\)"), r"\1"),  # [text](link) -> text
    (re.compile(r"https?://\S+"), "the link"),
    (re.compile(r"^\s*(?:#{1,6}|[-*+\u2022]|>)\s+", re.MULTILINE), ""),
    (re.compile(r"^\s*(?:[-*_]\s*){3,}$", re.MULTILINE), ""),
    # Square brackets are stage directions to ElevenLabs, and outside text could contain them.
    (re.compile(r"[*`~\[\]|<>]|(?<!\w)_|_(?!\w)"), ""),
    (re.compile(r"\u00b0\s*[FC]\b"), " degrees"),
    (re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\ufe0f\u200d]"), ""),
    (re.compile(r"\s+"), " "),
)


def speakable(text: str) -> str:
    """The same words without what only makes sense on a screen."""
    for pattern, spoken in _SPOKEN:
        text = pattern.sub(spoken, text)
    return text.strip()
