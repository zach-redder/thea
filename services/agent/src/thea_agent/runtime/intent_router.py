"""Picks the model tier for a turn (docs/agent-runtime.md#model-routing).

Tiers 1 (fast) and 2 (default) only for now. Tier 0 is runtime/reflexes.py, which runs first; tier 3
arrives with planning. Deterministic and free: no classifier call, so routing adds no latency.

Plain questions, greetings and thanks go to the fast model on every channel: measured on the real prompt,
its first token arrives in ~0.3-0.5 s against ~0.7-1.3 s for the default model. Everything else stays on the
default model. That includes banter: given the same prompt, the fast model answers a joke with "Fair. What do you need?"
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import IntEnum

from thea_agent.channels.base import ChannelKind

# Spoken requests run longer for the same intent ("hey thea what's the weather looking like").
FAST_MAX_WORDS = {ChannelKind.VOICE: 12, ChannelKind.WEB: 8, ChannelKind.PHONE: 8, ChannelKind.DESKTOP: 8}
# Words that signal the turn needs reasoning, not recall.
_THINKING_WORDS = re.compile(
    r"\b(why|how come|explain|plan|compare|should i|should we|help me|figure out|think|decide|review|debug"
    r"|analy[sz]e|write|draft|advice|worried|stressed)\b",
    re.IGNORECASE,
)


# Being asked to do something, not to talk. The fast model says "on it" and forgets to do it.
_LEAD_IN = r"^(?:(?:ok(?:ay)?|so|and|now|then|hey|thea|please|also|just|quick|alright|yeah|no|actually|cool)\W+)*"
_DOING = re.compile(
    _LEAD_IN
    + r"(?:(?:can|could|would|will) you (?:please |just )?|i (?:want|need) you to |go (?:ahead and |and )?|let'?s "
    r"|try to )?"
    r"(?:open|close|click|type|press|scroll|move|drag|find|search|look (?:up|for|at)|google|play|pause|skip|queue|put"
    r"|make|create|add|set|start|stop|finish|run|launch|install|write|save|delete|remove|rename|change|switch|fix"
    r"|update|edit|send|message|email|text|call|book|schedule|remind|log|mark|check|turn|copy|download|organi[sz]e"
    r"|clean|sort|record|track|cancel|do|get|pull|show|build|fill|order|buy|post|read|research)\b",
    re.IGNORECASE,
)


_QUESTION = re.compile(
    _LEAD_IN + r"(?:what|when|where|who|which|how (?:many|much|long|far|old|tall|big|late|early|hot|cold)"
    r"|(?:is|are|was|were|did|does|do|am|will|has|have) (?:it|the|there|i|my|any|we|this|that))(?:'s|'re)?\b",
    re.IGNORECASE,
)
# About her, or an opening to chat.
_CHATTING = re.compile(r"\b(?:you|your|you'?re|yourself)\b|\bwhat'?s (?:up|new|good|cooking)\b", re.IGNORECASE)
_PASSING = set(
    "hey hi hello thea morning good night goodnight bye later talk see ya thanks thank you ok okay cool great nice yes"
    " yeah yep no nope sure got it perfect alright".split()
)


def _quick(text: str) -> bool:
    """Nothing to be clever about: a greeting, thanks, or a plain question."""
    said = text.strip().replace("\u2019", "'")
    words = re.findall(r"[a-z']+", said.lower())
    if words and set(words) <= _PASSING:
        return True
    return _QUESTION.match(said) is not None and _CHATTING.search(said) is None


def asks_for_action(text: str) -> bool:
    return _DOING.match(text.strip()) is not None


class Tier(IntEnum):
    FAST = 1
    DEFAULT = 2


@dataclass(frozen=True)
class Route:
    tier: Tier
    model: str


def route(
    text: str,
    channel: ChannelKind,
    *,
    default_model: str | None,
    fast_model: str | None,
    deep_thread: bool = False,
) -> Route:
    """`deep_thread`: the previous reply was long and considered, so a terse follow-up isn't small talk."""
    small = len(text.split()) <= FAST_MAX_WORDS[channel] and not _THINKING_WORDS.search(text)
    wants_fast = small and _quick(text) and not deep_thread and not asks_for_action(text)
    if wants_fast and fast_model:
        return Route(Tier.FAST, fast_model)
    if default_model:
        return Route(Tier.DEFAULT, default_model)
    if fast_model:
        return Route(Tier.FAST, fast_model)
    raise ValueError("No model configured: set default_model / fast_model in thea.config")
