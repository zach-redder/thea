"""Tier 0: a plain device command is understood and done without a model call (docs/agent-runtime.md).

Strict on purpose. The whole sentence has to be one simple command, and its target has to be found in the
house; anything else (a second request, a time, a door, a word it doesn't know) returns None and the model
takes the turn. What it decides still runs through the ToolExecutor: same switches, same audit log.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from thea_agent.integrations.home_assistant import EVERYDAY, Device, HomeAssistant
from thea_agent.runtime.whereabouts import Whereabouts
from thea_agent.tools.registry import ToolContext, ToolFailure

logger = logging.getLogger(__name__)

TOOL = "home_control"
MAX_WORDS = 14
SCENE_WORDS = 5  # a scene is called by its name alone, so only short messages are worth a look
LOOK_S = 0.8  # the house answers quickly or the model takes the turn
REST_S = 60.0  # after it didn't: don't make every message wait for it
MAX_CHOICES = 4  # more than this isn't a short question
DIM = 30

_POLITE_BEFORE = re.compile(r"^(?:(?:hey|ok|okay|please|thea|just|can you|could you|would you|will you)\s+)+")
_POLITE_AFTER = re.compile(r"(?:\s+(?:please|thanks|thank you|for me|now|thea))+$")
_SWITCH = re.compile(
    r"^(?:(?:turn|switch|shut)\s+(?P<a>on|off)\s+(?P<t1>.+)"
    r"|(?:turn|switch|shut)\s+(?P<t2>.+?)\s+(?P<b>on|off)(?P<where>\s+in\s+(?:the\s+|my\s+)?[\w ]+)?"
    r"|(?P<t3>.+?)\s+(?P<c>on|off))$"
)
_LEVEL = re.compile(
    r"^(?:dim|set|turn|put)\s+(?P<t>.+?)(?:\s+(?:up|down))?\s+(?:to|at)\s+(?P<n>\d{1,3})\s*(?P<unit>%|percent|degrees)?$"
)
_DIM = re.compile(r"^dim\s+(?P<t>.+)$")
_RUN = re.compile(r"^(?:(?:activate|start|run|turn on|switch on|set)\s+)?(?:the\s+)?(?P<name>.+?)(?:\s+scene)?$")
_FILLER = {"the", "my", "a", "in", "of", "that", "this", "here", "room's"}
_ALL = {"all", "every", "everywhere"}
_KINDS = {
    "light": "light",
    "lights": "light",
    "fan": "fan",
    "fans": "fan",
    "thermostat": "climate",
    "heating": "climate",
    "heat": "climate",
    "ac": "climate",
}


@dataclass(frozen=True)
class Reflex:
    """What to say, and the tool call that makes it true. No arguments: only a question.

    `perform`: something bigger than one call; what it returns is what she says."""

    reply: str
    arguments: dict[str, Any] | None = None
    perform: Callable[[ToolContext], Awaitable[str]] | None = None


@dataclass(frozen=True)
class _Wish:
    target: str
    action: str
    extra: dict[str, Any] = field(default_factory=dict)
    done: str = ""


Act = Callable[[list[Device], str], Reflex]


def plain(text: str) -> str:
    words = re.sub(r"[^\w\s%']", " ", text.casefold())
    words = " ".join(words.split())
    return _POLITE_AFTER.sub("", _POLITE_BEFORE.sub("", words))


def _wish(said: str) -> _Wish | None:
    if m := _LEVEL.match(said):
        n, unit = int(m["n"]), m["unit"]
        if unit == "degrees" or (unit is None and _kind(m["t"]) == "climate"):
            return _Wish(m["t"], "set_temperature", {"temperature": n}, f"set to {n}.")
        if 1 <= n <= 100:
            return _Wish(m["t"], "turn_on", {"brightness_percent": n}, f"at {n}%.")
        return None
    if m := _DIM.match(said):
        return _Wish(m["t"], "turn_on", {"brightness_percent": DIM}, f"at {DIM}%.")
    if m := _SWITCH.match(said):
        way = m["a"] or m["b"] or m["c"]
        target = (m["t1"] or m["t2"] or m["t3"]) + (m["where"] or "")
        return _Wish(target, f"turn_{way}", {}, f"{way}.")
    return None


def _kind(target: str) -> str | None:
    words = [w for w in target.split() if w not in _FILLER | _ALL]
    return _KINDS.get(words[-1]) if words else None


def _words(text: str) -> list[str]:
    return re.findall(r"[\w']+", text.casefold())


def _choices(names: Iterable[str]) -> str:
    listed = sorted(set(names))
    return f"{', '.join(listed[:-1])} or {listed[-1]}"


class Reflexes:
    def __init__(self, home: HomeAssistant, whereabouts: Whereabouts) -> None:
        self._home = home
        self._whereabouts = whereabouts
        self._resting_until = 0.0

    async def consider(self, text: str, room: str | None) -> Reflex | None:
        """`room`: where it was said, when that's known. Never raises, and never takes long."""
        if not self._home.configured or len(text) > 200 or time.monotonic() < self._resting_until:
            return None
        said = plain(text)
        count = len(said.split())
        wish = _wish(said) if count <= MAX_WORDS else None
        if wish is None and not 0 < count <= SCENE_WORDS:
            return None
        try:
            async with asyncio.timeout(LOOK_S):
                devices = await self._home.devices()
                if scene := self._scene(said, devices):
                    return scene
                if wish is None:
                    return None
                return self._resolve(wish, devices, room or await self._whereabouts.room(devices))
        except (ToolFailure, TimeoutError) as err:
            logger.warning("the house didn't answer (%s); the model takes over", type(err).__name__)
            self._resting_until = time.monotonic() + REST_S
        except Exception as err:  # a reflex is a shortcut; the model can always take the turn
            logger.warning("a reflex failed (%s)", type(err).__name__)
        return None

    def _scene(self, said: str, devices: list[Device]) -> Reflex | None:
        m = _RUN.match(said)
        if m is None:
            return None
        name = m["name"]
        found = [d for d in devices if d.domain == "scene" and " ".join(_words(d.name)) in (name, f"{name} mode")]
        if len(found) != 1 or found[0].asks:
            return None
        return Reflex(f"{found[0].name} on.", {"devices": [found[0].id], "action": "turn_on"})

    def _resolve(self, wish: _Wish, devices: list[Device], here: str | None) -> Reflex | None:
        able = [d for d in devices if d.domain != "scene" and wish.action in EVERYDAY.get(d.domain, set())]
        if "brightness_percent" in wish.extra:
            able = [d for d in able if d.domain == "light"]

        def act(chosen: list[Device], name: str) -> Reflex:
            arguments = {"devices": sorted(d.id for d in chosen), "action": wish.action, **wish.extra}
            return Reflex(f"{name[:1].upper()}{name[1:]} {wish.done}", arguments)

        target = [w for w in _words(wish.target) if w not in _FILLER]
        exact = [d for d in devices if _words(d.name) == target]
        if len(exact) == 1:
            return act(exact, exact[0].name) if exact[0] in able else None

        everything = bool(_ALL & set(target))
        target = [w for w in target if w not in _ALL]
        room = self._named_room(target, devices)
        if room is not None:
            target = [w for w in target if w not in _words(room)]
        if not target:
            return None

        if len(target) == 1 and (kind := _KINDS.get(target[0])):
            return self._by_kind(kind, target[0], able, act, room=room, here=here, everything=everything)

        matches = [d for d in devices if set(target) <= set(_words(d.name)) and d.domain != "scene"]
        matches = [d for d in matches if d.domain not in ("sensor", "binary_sensor")]
        if any(d not in able for d in matches) or everything:
            return None  # a door by that name, or a wish this device can't fulfil
        for near in (room, here):
            nearby = [d for d in matches if d.room and near and d.room.casefold() == near.casefold()]
            if room is not None or nearby:
                matches = nearby
                break
        if len(matches) == 1:
            return act(matches, matches[0].name)
        if 1 < len(matches) <= MAX_CHOICES:
            return Reflex(f"Which one: {_choices(d.name for d in matches)}?")
        return None

    @staticmethod
    def _by_kind(
        kind: str, word: str, able: list[Device], act: Act, *, room: str | None, here: str | None, everything: bool
    ) -> Reflex | None:
        kindred = [d for d in able if d.domain == kind]
        plural = word if word.endswith("s") else f"{word}s"

        def named(chosen: list[Device], where: str) -> Reflex:
            return act(chosen, chosen[0].name if len(chosen) == 1 and kind != "light" else f"{where} {plural}")

        if room is None and everything:
            return act(kindred, f"all the {plural}") if kindred else None
        for near in (room, here):
            nearby = [d for d in kindred if d.room and near and d.room.casefold() == near.casefold()]
            if nearby:
                return named(nearby, str(nearby[0].room))
            if room is not None:
                return None
        rooms = {d.room for d in kindred}
        if len(kindred) == 1:
            return act(kindred, kindred[0].name)
        if len(rooms) == 1 and None not in rooms:
            return named(kindred, str(kindred[0].room))
        if 1 < len(rooms) <= MAX_CHOICES and None not in rooms:
            return Reflex(f"Which room: {_choices(str(r) for r in rooms)}? Or all of them?")
        return None

    @staticmethod
    def _named_room(target: list[str], devices: list[Device]) -> str | None:
        rooms = {d.room for d in devices if d.room and set(_words(d.room)) <= set(target)}
        return max(rooms, key=len) if rooms else None
