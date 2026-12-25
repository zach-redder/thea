"""What the screen says when she has done something (tools/cards.py)."""

from __future__ import annotations

from typing import Any

import pytest

from thea_agent.tools.cards import card
from thea_agent.tools.registry import ToolContext, ToolSpec


def spec(name: str, **more: Any) -> ToolSpec:
    async def handler(args: dict[str, Any], ctx: ToolContext) -> str:
        return ""

    return ToolSpec(name, "group", "", {}, handler, writes=True, **more)


@pytest.mark.parametrize(
    ("tool", "args", "title", "detail"),
    [
        ("memory_save", {"content": "Likes tea."}, "Remembered", "Likes tea."),
        ("preference_save", {"preference": "Use miles."}, "Noted for next time", "Use miles."),
        ("habit_add", {"name": "Read", "frequency": "daily"}, "Habit added", "Read"),
        ("habit_log", {"habit": "Read"}, "Habit done", "Read"),
        ("habit_log", {"habit": "Read", "status": "skipped"}, "Habit skipped", "Read"),
        ("reminder_set", {"text": "Call", "at": "2026-01-02T18:30"}, "Reminder set", "Call, 2026-01-02 18:30"),
        ("reminder_set", {"text": "Pasta", "in_minutes": 10}, "Reminder set", "Pasta, in 10 min"),
        ("reminder_set", {"text": "Egg", "in_minutes": 0.5}, "Reminder set", "Egg, in 30 s"),
        ("record_save", {"kind": "book", "fields": {"name": "Dune", "year": 1965}}, "Saved", "book: Dune, 1965"),
        ("memory_forget", {"memory": 4}, "Forgotten", ""),
    ],
)
def test_what_was_saved_is_said_in_a_few_words(tool: str, args: dict[str, Any], title: str, detail: str) -> None:
    assert card(spec(tool), args) == (title, detail)


def test_other_tools_say_what_their_approval_would() -> None:
    sent = spec("email_send", summarize=lambda a: f"Send to {a['to']}")
    assert card(sent, {"to": "a friend"}) == ("Done", "Send to a friend")


def test_work_on_the_pc_and_modes_show_in_another_way() -> None:
    assert card(spec("desktop_open", asks_elsewhere=True), {"target": "x"}) is None
    assert card(spec("mode_switch"), {"mode": "asleep"}) is None


def test_a_tool_without_a_line_of_its_own_says_nothing() -> None:
    assert card(spec("something_new"), {"secret": "x"}) is None


def test_odd_arguments_never_break_the_turn() -> None:
    assert card(spec("memory_save"), {}) == ("Remembered", "")
    broken = spec("email_send", summarize=lambda a: a["missing"])
    assert card(broken, {}) is None


def test_long_text_is_cut() -> None:
    made = card(spec("memory_save"), {"content": "word " * 100})
    assert made is not None and len(made[1]) <= 160 and made[1].endswith("…")
