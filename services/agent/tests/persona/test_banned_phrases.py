import pytest

from thea_agent.runtime.persona_guard import find_banned
from thea_agent.runtime.prompt_loader import load_core_fallback


def test_core_prompt_fallback_loads_and_is_the_persona() -> None:
    prompt = load_core_fallback()

    assert prompt.startswith("You are THEA.")
    assert "Never do any of these" in prompt


@pytest.mark.parametrize(
    "reply",
    [
        "I'm an AI assistant, how can I help you today?",
        "Certainly! I'd be happy to help with that.",
        "Done. Is there anything else I can help with?",
        "As an AI, I don't have preferences.",
        "I’d be happy to look into it.",  # typographic apostrophe
    ],
)
def test_boilerplate_replies_are_flagged(reply: str) -> None:
    assert find_banned(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "Yeah, most of the afternoon. Take the jacket.",
        "Rough one? You were up until 2. Want me to clear the evening?",
        "Done, living room's at 30%.",
    ],
)
def test_human_replies_pass(reply: str) -> None:
    assert find_banned(reply) == []


# Canned model outputs as they'd come back per channel: the guard is the cheap, deterministic gate.
CANNED_OUTPUTS = {
    "voice": ["Yeah, most of the afternoon.", "On it.", "It's ten past nine."],
    "web": ["Here's the fix: swap the two lines.", "Done. I moved it to Friday."],
}


@pytest.mark.parametrize("reply", [r for replies in CANNED_OUTPUTS.values() for r in replies])
def test_canned_outputs_pass_the_guard(reply: str) -> None:
    assert find_banned(reply) == []


def test_the_persona_prompt_itself_names_the_banned_openers_only_as_things_to_avoid() -> None:
    prompt = load_core_fallback()
    # It quotes the phrases in its "Never do any of these" list, and nowhere before it.
    never = prompt.index("Never do any of these")
    assert find_banned(prompt[:never]) == []
