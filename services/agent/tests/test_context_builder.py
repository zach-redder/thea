"""The prompt is assembled most-stable-first, and the cached prefix is byte-identical turn to turn."""

from datetime import UTC, datetime

import pytest

from thea_agent.channels.base import ChannelKind
from thea_agent.runtime.context_builder import (
    CHANNEL_STYLES,
    LiveContext,
    MemoryNote,
    PromptLayers,
    Turn,
    build_request,
    normalize_turns,
)

LAYERS = PromptLayers(
    core="You are THEA.",
    profile_block="## Profile\nname: Sam Example",
    situational=["Global guidance one.", "Global guidance two."],
)
T1 = datetime(2026, 12, 23, 14, 5, tzinfo=UTC)
T2 = datetime(2026, 12, 23, 14, 9, tzinfo=UTC)


def live(now: datetime, room: str | None = None) -> LiveContext:
    return LiveContext(now=now, timezone="America/New_York", location="Springfield", room=room)


def test_stable_prefix_is_byte_identical_across_turns() -> None:
    turn1 = build_request(LAYERS, ChannelKind.WEB, live(T1), history=[], user_message="hi")
    turn2 = build_request(
        LAYERS,
        ChannelKind.WEB,
        live(T2, room="office"),
        history=[Turn("user", "hi"), Turn("assistant", "hey")],
        user_message="what's up",
    )
    assert turn1.system[0] == turn2.system[0]
    assert turn1.system[0]["cache_control"] == {"type": "ephemeral"}


def test_switching_device_keeps_the_cached_prefix() -> None:
    # A conversation moves between web, phone and voice; each switch must still hit the cache.
    prefixes = {
        build_request(LAYERS, channel, live(T1), history=[], user_message="hi").system[0]["text"]
        for channel in ChannelKind
    }
    assert len(prefixes) == 1


def test_prefix_layers_are_in_cache_order_and_contain_no_time() -> None:
    prefix = build_request(LAYERS, ChannelKind.WEB, live(T1), history=[], user_message="hi").system[0]["text"]
    markers = ("You are THEA.", "name: Sam Example", "Global guidance one.", "Global guidance two.")
    order = [prefix.index(m) for m in markers]
    assert order == sorted(order)
    assert CHANNEL_STYLES[ChannelKind.WEB] not in prefix
    assert "2026" not in prefix and "14:05" not in prefix


def test_empty_layers_are_left_out_cleanly() -> None:
    bare = PromptLayers(core="You are THEA.", profile_block="", situational=[])
    prefix = build_request(bare, ChannelKind.VOICE, live(T1), history=[], user_message="hi").system[0]["text"]
    assert "\n\n\n" not in prefix
    assert prefix.startswith("You are THEA.")


@pytest.mark.parametrize("channel", list(ChannelKind))
def test_every_channel_has_its_own_style_block_after_the_breakpoint(channel: ChannelKind) -> None:
    request = build_request(LAYERS, channel, live(T1), history=[], user_message="hi")
    assert CHANNEL_STYLES[channel] in request.system[1]["text"]
    assert len(set(CHANNEL_STYLES.values())) == len(ChannelKind)


def test_live_context_comes_after_the_breakpoint_in_local_time() -> None:
    request = build_request(LAYERS, ChannelKind.VOICE, live(T1, room="kitchen"), history=[], user_message="hi")
    assert len(request.system) == 2
    assert "cache_control" not in request.system[1]
    text = request.system[1]["text"]
    assert "Wednesday 23 December 2026, 9:05 AM" in text  # 14:05 UTC in New York
    assert "kitchen" in text and "Springfield" in text


def test_messages_strictly_alternate_and_end_with_the_new_user_message() -> None:
    request = build_request(
        LAYERS,
        ChannelKind.WEB,
        live(T1),
        history=[Turn("user", "a"), Turn("assistant", "b")],
        user_message="c",
    )
    assert request.messages == [
        {"role": "user", "content": "a"},
        {"role": "assistant", "content": "b"},
        {"role": "user", "content": "c"},
    ]


def test_normalize_merges_repeated_roles_and_drops_a_leading_assistant() -> None:
    # A failed turn leaves an unanswered user message; the next one must not break alternation.
    turns = [Turn("assistant", "stray"), Turn("user", "a"), Turn("user", "a again"), Turn("assistant", "b")]
    assert normalize_turns(turns) == [Turn("user", "a\n\na again"), Turn("assistant", "b")]


def test_memories_go_after_the_breakpoint_oldest_first_with_local_dates() -> None:
    notes = [
        MemoryNote(datetime(2026, 12, 22, 20, 0, tzinfo=UTC), "Moved the billing launch to Friday."),
        MemoryNote(datetime(2026, 11, 3, 15, 0, tzinfo=UTC), "Maya is their sister."),
        MemoryNote(None, "Prefers oat milk."),
    ]
    with_memories = build_request(LAYERS, ChannelKind.WEB, live(T1), history=[], user_message="hi", memories=notes)
    without = build_request(LAYERS, ChannelKind.WEB, live(T1), history=[], user_message="hi")

    assert with_memories.system[0] == without.system[0]  # cached prefix untouched
    live_text = with_memories.system[1]["text"]
    section = live_text[live_text.index("# What you remember") : live_text.index("# Right now")]
    assert section.splitlines()[2:5] == [
        "- Prefers oat milk.",
        "- 3 Nov 2026: Maya is their sister.",
        "- 22 Dec 2026: Moved the billing launch to Friday.",
    ]
    assert "# What you remember" not in without.system[1]["text"]
