"""A few words for the screen when a tool has changed something: "Reminder set", "Call the bank, in 10 min".

They reach every open screen (channels/live.py) and appear in the desktop app as holograms (docs/desktop.md).
"""

from __future__ import annotations

from typing import Any

from thea_agent.tools.registry import ToolSpec, default_summary

MAX_CHARS = 160
Card = tuple[str, str]

_LINES: dict[str, tuple[str, str]] = {  # tool: (title, the argument that says what)
    "memory_save": ("Remembered", "content"),
    "memory_forget": ("Forgotten", ""),
    "preference_save": ("Noted for next time", "preference"),
    "preference_forget": ("Dropped that habit of mine", ""),
    "habit_add": ("Habit added", "name"),
    "task_add": ("Task added", "title"),
    "reminder_clear": ("Reminder cleared", "reminder"),
    "transcript_start": ("Writing this down", ""),
    "transcript_stop": ("Transcript saved", ""),
}
_LOGGED = {"done": "Habit done", "skipped": "Habit skipped", "missed": "Habit missed", "clear": "Habit unchecked"}


def card(spec: ToolSpec, args: dict[str, Any]) -> Card | None:
    """(title, detail), or None when there's nothing to say or it shows in another way."""
    if spec.asks_elsewhere:
        return None  # work on the PC shows where it happens
    try:
        found = _card(spec, args)
    except Exception:  # a courtesy: odd arguments mustn't touch the turn
        return None
    if found is None:
        return None
    title, detail = found
    detail = " ".join(detail.split())
    return title, detail if len(detail) <= MAX_CHARS else detail[: MAX_CHARS - 1].rstrip() + "…"


def _card(spec: ToolSpec, args: dict[str, Any]) -> Card | None:
    if (line := _LINES.get(spec.name)) is not None:
        return line[0], str(args.get(line[1], ""))
    match spec.name:
        case "habit_log":
            return _LOGGED[args.get("status", "done")], str(args["habit"])
        case "task_update":
            done = {"done": "Task done", "remove": "Task removed", "reopen": "Task back on the list"}
            return done.get(str(args.get("do")), "Task changed"), str(args.get("title", args["task"]))
        case "reminder_set":
            return "Reminder set", str(args["text"]) + _when(args)
        case "record_save":
            values = [str(v) for v in args["fields"].values() if isinstance(v, str | int | float)]
            return "Saved", f"{args['kind']}: {', '.join(values[:3])}"
    return None if spec.summarize is default_summary else ("Done", spec.summarize(args))


def _when(args: dict[str, Any]) -> str:
    if "at" in args:
        return ", " + str(args["at"]).replace("T", " ")
    if "in_minutes" not in args:
        return ""
    minutes = float(args["in_minutes"])
    return f", in {round(minutes * 60)} s" if minutes < 1 else f", in {minutes:g} min"
