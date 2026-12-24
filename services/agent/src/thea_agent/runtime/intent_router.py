"""Picks the model tier for a turn (docs/agent-runtime.md#model-routing).

Phase 1 has tiers 1 (fast) and 2 (default) only; tier 0 reflexes arrive with tools and tier 3
with planning. Deterministic and free: no classifier call, so routing adds no latency. Voice
leans fast, typed chat leans default.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import IntEnum

from thea_agent.channels.base import ChannelKind

FAST_MAX_WORDS = 12
# Words that signal the turn needs reasoning, not recall.
_THINKING_WORDS = re.compile(
    r"\b(why|how come|explain|plan|compare|should i|help me|figure out|think|decide|review|debug|analy[sz]e)\b",
    re.IGNORECASE,
)


class Tier(IntEnum):
    FAST = 1
    DEFAULT = 2


@dataclass(frozen=True)
class Route:
    tier: Tier
    model: str


def route(text: str, channel: ChannelKind, *, default_model: str | None, fast_model: str | None) -> Route:
    wants_fast = (
        channel is ChannelKind.VOICE and len(text.split()) <= FAST_MAX_WORDS and not _THINKING_WORDS.search(text)
    )
    if wants_fast and fast_model:
        return Route(Tier.FAST, fast_model)
    if default_model:
        return Route(Tier.DEFAULT, default_model)
    if fast_model:
        return Route(Tier.FAST, fast_model)
    raise ValueError("No model configured: set default_model / fast_model in thea.config")
