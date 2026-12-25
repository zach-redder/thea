"""A yes or no to something she's asking, said out loud or typed (ADR 0025).

Only words that are nothing but an answer count, only from code that handles Zach's own words, and never from the
model: what she reads can't talk her into approving something. No is taken from anyone, yes only from him.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from typing import Literal

from thea_agent.channels.desktop import DesktopLink
from thea_agent.tools.executor import APPROVAL_TIMEOUT_S
from thea_db.control_store import ControlStore

Meaning = Literal["yes", "no", "no, but"]
# What came of it. who: couldn't tell whose voice; for me: maybe said to someone else; several: which one?; tap: too
# important for a voice she can't be sure of; ignored: a yes that isn't his to give.
Settled = Literal["yes", "no", "no, but", "who", "for me", "several", "tap", "ignored"]
Speaker = Literal["owner", "other", "unclear"]

NEEDS_HIS_VOICE = frozenset({"home_secure"})
TOO_FRESH_S = 1.0  # a yes this soon was meant for whatever came before the question

SAY: dict[Settled, str] = {
    "who": "I can't tell whose voice that is. Say a few more words, or tap it. Is that a yes?",
    "for me": "Was that a yes for me?",
    "several": "There's more than one thing waiting for you. Tap the one you mean.",
    "tap": "That one I only do when I'm sure it's you, so tap it.",
}

_FILLER = r"(?:thea|hey|oh|um+|uh+|well|please|thanks|thank you|then|now|just|that's|that is|it's|its)"
_IT = r"(?:it|that|this|them|so)"
_YES = (
    r"(?:yes|yeah|yep|yup|yea|sure|ok|okay|absolutely|definitely|of course|go ahead|go for it|do so|fine|approved?"
    rf"|confirm(?:ed)?|sounds good|all good|(?:it'?s|that was|this is) me|i'?m sure|do {_IT})"
)
# "Yes, run it": fine beside a yes, but on its own it may be a request.
_ECHO = rf"(?:(?:run|send|delete|open|install|post|move|close|start|remove|unlock|lock|create|replace) {_IT})"
_NO = (
    rf"(?:no|nope|nah|no way|not now|not yet|never ?mind|cancel(?: {_IT})?|stop(?: {_IT})?|leave {_IT}|skip {_IT}"
    rf"|(?:don'?t|do not)(?: (?:do|run|send|delete|open|install|post|move|close|start|remove) {_IT})?)"
)
_ONLY_YES = re.compile(rf"(?:{_FILLER} )*{_YES}(?: (?:{_YES}|{_ECHO}|{_FILLER}))*")
_ONLY_NO = re.compile(rf"(?:{_FILLER} )*{_NO}(?: (?:{_NO}|{_FILLER}))*")
_STARTS_WITH_NO = re.compile(r"(?:no|nope|nah|don'?t|do not)\b")


def meaning(said: str) -> Meaning | None:
    """ "no, but": a no with more to it, which still has to be heard as a request."""
    words = " ".join(re.sub(r"[^\w\s']", " ", said.casefold().replace("\u2019", "'")).split())
    if _ONLY_YES.fullmatch(words):
        return "yes"
    if _ONLY_NO.fullmatch(words):
        return "no"
    return "no, but" if _STARTS_WITH_NO.match(words) else None


class Answers:
    def __init__(self, control: ControlStore, desktop: DesktopLink, clock: Callable[[], datetime]) -> None:
        self._control = control
        self._desktop = desktop
        self._clock = clock

    async def settle(
        self, said: str, *, speaker: Speaker | None = None, over_her: bool = False, for_her: bool = True
    ) -> Settled | None:
        """None: that wasn't an answer, or nothing was asked. `speaker` is None for someone signed in, or a voice
        with nothing to compare it with. `over_her`: she was talking, so it may be her own voice.
        `for_her`: False when it may have been said to someone else, or into a phone."""
        meant = meaning(said)
        if meant is None:
            return None
        approvals = await self._control.pending_approvals(self._clock())
        question = self._desktop.question
        if not approvals and question is None:
            return None
        if meant != "yes":
            for approval in approvals:
                await self._control.decide(approval.id, "denied")
            await self._desktop.answer(False)
            return meant

        ages = [APPROVAL_TIMEOUT_S - (a.expires_at - self._clock()).total_seconds() for a in approvals]
        if question is not None:
            ages.append(question.age_s)
        if min(ages) < TOO_FRESH_S:
            return None
        if speaker == "other" or (over_her and speaker != "owner"):
            return "ignored"
        if speaker == "unclear":
            return "who"
        if not for_her:
            return "for me"
        if len(ages) > 1:
            return "several"
        if question is not None:
            return "yes" if await self._desktop.answer(True) else None
        [approval] = approvals
        if approval.tool in NEEDS_HIS_VOICE and speaker != "owner":
            return "tap"
        return "yes" if await self._control.decide(approval.id, "approved") else None
