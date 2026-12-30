"""What THEA puts on the screen beside her words (docs/desktop.md#the-hologram).

A tool can return one with its answer (`ToolOutput.view`), and `show_on_screen` lets her make one herself.
They only go to Zach's own screens, and they never carry buttons or links: nothing here can ask for a yes.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

GROUP = "herself"
MOST_ROWS = 8
MOST_PARTS = 24
MOST_COPIES = 40


def _solid(size: tuple[float, float, float]) -> tuple[float, float, float]:
    if min(size) < 0 or sum(side > 0 for side in size) < 2:  # flat is fine, a line or a point isn't
        raise ValueError("a part needs a size")
    return size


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
    name: Literal["day", "tasks", "focus", "habits", "pc", "pc_model"]


Triple = tuple[float, float, float]


class ModelPart(BaseModel):
    """One simple shape, or several of it in a circle. The page draws it; nothing in here runs."""

    model_config = ConfigDict(allow_inf_nan=False)

    name: str = Field(min_length=1, max_length=40)
    shape: Literal["box", "cylinder", "cone", "ball", "ring"]
    size: Annotated[Triple, AfterValidator(_solid)]
    at: Triple = (0, 0, 0)
    tilt: Triple = (0, 0, 0)
    repeat: int = Field(default=1, ge=1, le=MOST_COPIES)
    note: str = Field(default="", max_length=140)


class ModelView(BaseModel):
    """A model that hangs in the air, to turn, enlarge and take apart by hand (ADR 0036)."""

    kind: Literal["model"] = "model"
    title: str = Field(min_length=1, max_length=60)
    parts: list[ModelPart] = Field(min_length=1, max_length=MOST_PARTS)


Shown = WeatherView | AgendaView | MusicView | SheetView | BuiltInView | ModelView
View = Annotated[Shown, Field(discriminator="kind")]


def show_tool(show: Callable[[Shown], bool]) -> ToolSpec:
    """`show` says whether a screen was there to show it on."""

    async def handler(args: dict[str, Any], ctx: ToolContext) -> str:
        what = args["what"]
        if what in ("day", "tasks", "habits", "pc", "pc_model"):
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
            "(his day, his habits, how the computer is doing); pc_model is his computer as a 3D model "
            "to take apart; facts, steps and bars show your title and rows. Not for "
            "a one-line answer, and not for weather, calendar or music: those appear by themselves."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "what": {
                    "type": "string",
                    "enum": ["facts", "steps", "bars", "day", "tasks", "habits", "pc", "pc_model"],
                },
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


def model_tool(show: Callable[[Shown], bool]) -> ToolSpec:
    async def handler(args: dict[str, Any], ctx: ToolContext) -> str:
        try:
            view = ModelView.model_validate({"title": args["title"], "parts": args["parts"]})
        except (KeyError, ValidationError) as err:
            raise ToolFailure(f"That can't be drawn: {err}") from err
        if not show(view):
            raise ToolFailure("No screen is open to show it on, so describe it instead.")
        return "It's in the air in front of him. Say one or two sentences about it, not how it's built."

    xyz = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
    return ToolSpec(
        name="show_model",
        group=GROUP,
        description=(
            "Put a 3D holographic model in the air that Zach can turn, enlarge and take apart with his hands. For when "
            "he asks to see a thing, or how something is built or works: an engine, a molecule, the planets, a house. "
            "Make it recognizable, with the parts that matter, usually 6 to 14; keep names short and put a fact in the "
            "note. Any unit, but one for everything. y is up and the main axis; the middle of the model is at 0,0,0. "
            "Use repeat for what stands around the axis (blades, bolts, pistons): give the place of the first. For his "
            "own computer use show_on_screen with pc_model."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "title": {"type": "string", "minLength": 1, "maxLength": 60},
                "parts": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MOST_PARTS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string", "minLength": 1, "maxLength": 40},
                            "shape": {
                                "type": "string",
                                "enum": ["box", "cylinder", "cone", "ball", "ring"],
                                "description": "Cylinder, cone and ring stand around y; a cone points up",
                            },
                            "size": {
                                **xyz,
                                "description": "Width, height, depth. Ring: across, thick, thick",
                            },
                            "at": {**xyz, "description": "Its middle. Left out: 0,0,0"},
                            "tilt": {**xyz, "description": "Degrees around x, y, z"},
                            "repeat": {"type": "integer", "minimum": 1, "maximum": MOST_COPIES},
                            "note": {"type": "string", "maxLength": 140},
                        },
                        "required": ["name", "shape", "size"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["title", "parts"],
            "additionalProperties": False,
        },
        handler=handler,
        outside=False,
        activity="Building the model",
    )
