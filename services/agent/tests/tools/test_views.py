"""What she puts on the screen beside her words (tools/views.py)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from thea_agent.channels.live import LiveFeed
from thea_agent.tools.registry import ToolContext, ToolFailure
from thea_agent.tools.views import BuiltInView, ModelView, SheetView, model_tool, show_tool

CTX = ToolContext(session_id=1, now=datetime(2026, 12, 25, tzinfo=UTC), timezone="UTC", location=None)


async def shown(args: dict[str, Any], *, open_: bool = True) -> list[Any]:
    seen: list[Any] = []

    def show(view: Any) -> bool:
        seen.append(view)
        return open_

    await show_tool(show).handler(args, CTX)
    return seen


async def test_she_can_put_facts_steps_and_bars_up() -> None:
    [view] = await shown({"what": "steps", "title": "Tea", "rows": [{"label": "Boil water"}]})
    assert isinstance(view, SheetView) and (view.title, view.look, view.rows[0].label) == ("Tea", "steps", "Boil water")
    [bars] = await shown({"what": "bars", "title": "Runs", "rows": [{"label": "Mon", "amount": 5}]})
    assert bars.rows[0].amount == 5


async def test_some_instruments_fill_themselves_in() -> None:
    assert await shown({"what": "pc"}) == [BuiltInView(name="pc")]


@pytest.mark.parametrize(
    "args",
    [
        {"what": "facts"},
        {"what": "facts", "title": "Empty"},
        {"what": "bars", "title": "No numbers", "rows": [{"label": "Mon"}]},
    ],
)
async def test_a_half_filled_one_is_sent_back(args: dict[str, Any]) -> None:
    with pytest.raises(ToolFailure):
        await shown(args)


async def test_without_a_screen_she_says_it_instead() -> None:
    with pytest.raises(ToolFailure, match="say it instead"):
        await shown({"what": "day"}, open_=False)


def test_only_the_hologram_counts_as_a_screen_for_them() -> None:
    live = LiveFeed()
    with live.watch():
        assert live.watched and not live.projected
        with live.watch(hologram=True):
            assert live.projected
    assert not live.projected


async def built(args: dict[str, Any], *, open_: bool = True) -> list[Any]:
    seen: list[Any] = []

    def show(view: Any) -> bool:
        seen.append(view)
        return open_

    await model_tool(show).handler(args, CTX)
    return seen


async def test_she_can_build_a_model_out_of_simple_parts() -> None:
    hub = {"name": "Hub", "shape": "cylinder", "size": [1, 3, 1]}
    rotor = {"name": "Blades", "shape": "box", "size": [2, 0.1, 0.4], "at": [2, 0, 0], "repeat": 12, "note": "Titanium"}
    [view] = await built({"title": "Turbine", "parts": [hub, rotor]})
    assert isinstance(view, ModelView) and view.title == "Turbine"
    assert view.parts[0].at == (0, 0, 0) and view.parts[0].repeat == 1
    assert (view.parts[1].repeat, view.parts[1].note) == (12, "Titanium")


@pytest.mark.parametrize(
    "part",
    [
        {"name": "Flat", "shape": "box", "size": [1, 1]},
        {"name": "Nothing", "shape": "box", "size": [0, 0, 0]},
        {"name": "Endless", "shape": "ball", "size": [1, 1, 1], "repeat": 5000},
        {"name": "Nowhere", "shape": "ball", "size": [1, 1, 1], "at": [float("nan"), 0, 0]},
    ],
)
async def test_a_part_that_cannot_be_drawn_is_sent_back(part: dict[str, Any]) -> None:
    with pytest.raises(ToolFailure):
        await built({"title": "Broken", "parts": [part]})


async def test_a_model_needs_a_screen() -> None:
    with pytest.raises(ToolFailure, match="No screen"):
        await built({"title": "Cube", "parts": [{"name": "Cube", "shape": "box", "size": [1, 1, 1]}]}, open_=False)
