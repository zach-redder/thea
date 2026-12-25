"""Tier routing (docs/agent-runtime.md#model-routing): plain questions and thanks go fast on every channel."""

from typing import TypedDict

import pytest

from thea_agent.channels.base import ChannelKind
from thea_agent.runtime.intent_router import Tier, asks_for_action, route


class Models(TypedDict):
    default_model: str
    fast_model: str


MODELS: Models = {"default_model": "model-big", "fast_model": "model-small"}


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


@pytest.mark.parametrize("text", ["thanks", "hey", "ok cool, talk later", "is it going to rain tomorrow?"])
@pytest.mark.parametrize("channel", [ChannelKind.WEB, ChannelKind.PHONE, ChannelKind.DESKTOP])
def test_quick_typed_turns_go_fast(text: str, channel: ChannelKind) -> None:
    # Haiku's first token arrives ~3x sooner than Sonnet's; these don't need the big model.
    assert route(text, channel, **MODELS).tier is Tier.FAST


@pytest.mark.parametrize(
    "text",
    [
        "should I push the launch a day? I'm wiped.",  # judgment
        "can you write me a quick message to send to Maya about Friday",  # over the typed word limit
    ],
)
def test_typed_turns_that_need_thought_or_length_go_default(text: str) -> None:
    assert route(text, ChannelKind.WEB, **MODELS).tier is Tier.DEFAULT


@pytest.mark.parametrize(
    "text",
    [
        "you're kind of slow today",
        "wow okay. rude",
        "I just made my fourth coffee",
        "could a duck run a company",
        "what's up",
        "how are you",
        "what do you think of my haircut",
        "nah you're wrong",
    ],
)
@pytest.mark.parametrize("channel", list(ChannelKind))
def test_banter_goes_to_the_model_that_is_good_at_it(text: str, channel: ChannelKind) -> None:
    assert route(text, channel, **MODELS).tier is Tier.DEFAULT


@pytest.mark.parametrize(
    "text",
    [
        "hey thea what time is it",
        "how many ounces in a pound",
        "when is my next meeting",
        "quick, what's 18 percent of 240",
    ],
)
def test_a_plain_question_goes_fast(text: str) -> None:
    assert route(text, ChannelKind.VOICE, **MODELS).tier is Tier.FAST


def test_short_follow_up_in_a_deep_thread_stays_default() -> None:
    # "yes, do that" after a long, considered answer needs the model that gave it.
    assert route("yes, do that", ChannelKind.WEB, **MODELS, deep_thread=True).tier is Tier.DEFAULT
    assert route("yes, do that", ChannelKind.VOICE, **MODELS, deep_thread=True).tier is Tier.DEFAULT


def test_missing_fast_model_falls_back_to_default() -> None:
    decision = route("thanks", ChannelKind.VOICE, default_model="model-big", fast_model=None)
    assert decision.model == "model-big"


def test_no_models_configured_is_an_error() -> None:
    with pytest.raises(ValueError, match="thea.config"):
        route("hi", ChannelKind.WEB, default_model=None, fast_model=None)


@pytest.mark.parametrize(
    "text", ["open spotify", "can you add a habit", "okay now click the blue button", "find my essay"]
)
def test_being_asked_to_do_something_goes_to_the_better_model(text: str) -> None:
    assert route(text, ChannelKind.VOICE, **MODELS).tier is Tier.DEFAULT


@pytest.mark.parametrize("text", ["what's playing", "I opened it already", "thanks for that", "how are you"])
def test_talking_is_not_asking_for_something(text: str) -> None:
    assert not asks_for_action(text)
