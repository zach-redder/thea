"""What THEA puts on the screen beside her words (docs/desktop.md#the-hologram).

A tool can return one with its answer (`ToolOutput.view`), and `show_on_screen` lets her make one herself.
They only go to Zach's own screens, and they never carry buttons or links: nothing here can ask for a yes.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

GROUP = "herself"
MOST_ROWS = 8


class WeatherDay(BaseModel):
    day: date
    code: int  # WMO weather code
    high: float  # Celsius, like all of these
    low: float
    rain: int | None


class WeatherView(BaseModel):
    kind: Literal["weather"] = "weather"
    place: str
    temperature: float
    code: int
    text: str
    wind: float  # km/h
    hours: list[float]  # from now on, one an hour
    days: list[WeatherDay]


class AgendaEvent(BaseModel):
    title: str
    start: datetime | date
    end: datetime | date
    all_day: bool


class AgendaView(BaseModel):
    kind: Literal["agenda"] = "agenda"
    events: list[AgendaEvent]


class MusicView(BaseModel):
    kind: Literal["music"] = "music"
    title: str
    by: str


class Row(BaseModel):
    label: str = Field(max_length=60)
    value: str = Field(default="", max_length=120)
    amount: float | None = Field(default=None, description="For bars: how much, as a plain number.")


class SheetView(BaseModel):
    """Whatever she wants to show: facts, a list, steps, or amounts next to each other."""

    kind: Literal["sheet"] = "sheet"
    title: str
    look: Literal["facts", "steps", "bars"]
    rows: list[Row]


class BuiltInView(BaseModel):
    """An instrument the screen fills in itself, from the same pages the dashboard uses."""

    kind: Literal["instrument"] = "instrument"
    name: Literal["day", "habits", "pc"]


View = Annotated[WeatherView | AgendaView | MusicView | SheetView | BuiltInView, Field(discriminator="kind")]


def show_tool(show: Callable[[WeatherView | AgendaView | MusicView | SheetView | BuiltInView], bool]) -> ToolSpec:
    """`show` says whether a screen was there to show it on."""

    async def handler(args: dict[str, Any], ctx: ToolContext) -> str:
        what = args["what"]
        if what in ("day", "habits", "pc"):
            shown = show(BuiltInView(name=what))
        elif not args.get("rows") or not args.get("title"):
            raise ToolFailure("That needs a title and rows.")
        else:
            rows = [Row(**row) for row in args["rows"]]
            if what == "bars" and any(row.amount is None for row in rows):
                raise ToolFailure("Every bar needs an amount.")
            shown = show(SheetView(title=args["title"], look=what, rows=rows))
        if not shown:
            raise ToolFailure("No screen is open to show it on, so say it instead.")
        return "It's on the screen. Say only the short version; don't read it out."

    return ToolSpec(
        name="show_on_screen",
        group=GROUP,
        description=(
            "Put something in front of Zach as a hologram, while you talk. Use it on your own whenever a glance beats "
            "listening: several facts, steps to follow, a comparison, numbers. day, habits and pc fill themselves in "
            "(his day, his habits, how the computer is doing); facts, steps and bars show your title and rows. Not for "
            "a one-line answer, and not for weather, calendar or music: those appear by themselves."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "what": {"type": "string", "enum": ["facts", "steps", "bars", "day", "habits", "pc"]},
                "title": {"type": "string", "minLength": 1, "maxLength": 60},
                "rows": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MOST_ROWS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {"type": "string", "minLength": 1, "maxLength": 60},
                            "value": {"type": "string", "maxLength": 120},
                            "amount": {"type": "number", "minimum": 0, "description": "Bars only"},
                        },
                        "required": ["label"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["what"],
        },
        handler=handler,
        outside=False,
        activity="Putting it on the screen",
    )
