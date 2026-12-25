"""Picks the model tier for a turn (docs/agent-runtime.md#model-routing).

Tiers 1 (fast) and 2 (default) only for now. Tier 0 is runtime/reflexes.py, which runs first; tier 3
arrives with planning. Deterministic and free: no classifier call, so routing adds no latency.

Short, casual turns go to the fast model on every channel: measured on the real prompt, its
first token arrives in ~0.3 s against ~0.7-1.3 s for the default model. Anything that asks for
judgment, runs long, or follows a long considered answer stays on the default model.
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
    wants_fast = not deep_thread and len(text.split()) <= FAST_MAX_WORDS[channel] and not _THINKING_WORDS.search(text)
    if wants_fast and fast_model:
        return Route(Tier.FAST, fast_model)
    if default_model:
        return Route(Tier.DEFAULT, default_model)
    if fast_model:
        return Route(Tier.FAST, fast_model)
    raise ValueError("No model configured: set default_model / fast_model in thea.config")
