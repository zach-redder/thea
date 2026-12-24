"""Tier routing (docs/agent-runtime.md#model-routing): fast for short voice turns, default otherwise."""

import pytest

from thea_agent.channels.base import ChannelKind
from thea_agent.runtime.intent_router import Tier, route

MODELS = {"default_model": "model-big", "fast_model": "model-small"}


@pytest.mark.parametrize("text", ["what time is it", "thanks", "is it raining?"])
def test_short_voice_turns_go_fast(text: str) -> None:
    decision = route(text, ChannelKind.VOICE, **MODELS)
    assert (decision.tier, decision.model) == (Tier.FAST, "model-small")


@pytest.mark.parametrize(
    "text",
    [
        "why did the deploy fail last night",  # reasoning words escalate even when short
        "help me plan the week, I have the launch Thursday and two calls Friday and I'm behind on everything",
    ],
)
def test_voice_turns_that_need_thought_go_default(text: str) -> None:
    assert route(text, ChannelKind.VOICE, **MODELS).tier is Tier.DEFAULT


def test_typed_chat_defaults_to_the_default_tier() -> None:
    assert route("thanks", ChannelKind.WEB, **MODELS).tier is Tier.DEFAULT


def test_missing_fast_model_falls_back_to_default() -> None:
    decision = route("thanks", ChannelKind.VOICE, default_model="model-big", fast_model=None)
    assert decision.model == "model-big"


def test_no_models_configured_is_an_error() -> None:
    with pytest.raises(ValueError, match="thea.config"):
        route("hi", ChannelKind.WEB, default_model=None, fast_model=None)
