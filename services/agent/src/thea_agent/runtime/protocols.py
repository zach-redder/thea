"""Protocols: "movie night" or "focus" changes the lights, the music, the windows and her manner at once (ADR 0028).

Saying the name is enough: no model is asked, so it happens right away. The steps are ordinary tool calls that go
through the ToolExecutor, with the same switches, the same questions and the same record. Only what's easily undone
can be a step, because nobody looks at the words again when it runs. How she is meanwhile goes with the live context,
never into the cached prompt.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError
from redis.asyncio import Redis
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.llm.claude_client import ToolUse
from thea_agent.runtime.preferences import one_line
from thea_agent.runtime.reflexes import plain
from thea_agent.tools.executor import ToolEvent, ToolExecutor, ToolOutcome, invalid_arguments
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo, prompts_repo, tool_repo
from thea_db.repositories.tool_repo import ToolGroup

if TYPE_CHECKING:
    from thea_agent.runtime.offers import Offers

GROUP = "herself"
KEPT = "protocol"
LIGHTS = "all lights"  # stands for every light in the house, also the ones he gets later
MAX_KEPT, MAX_STEPS, MAX_NAME = 20, 10, 40
LASTS = timedelta(hours=12)
ANY_GAME = "any game"  # in offer_for
NORMAL = "back to normal"
MARK = "a protocol"  # in read_outside
_ACTIVE = "protocol:active"

# What a step may be, and what to call it when it didn't work.
STEPS = {
    "home_control": "the lights",
    "spotify_play": "the music",
    "spotify_control": "the music",
    "desktop_open": "opening something",
    "desktop_windows": "the windows",
    "show_on_screen": "the screen",
}
PANELS = {"day": "your day", "habits": "your habits", "pc": "how the PC is doing"}  # these fill themselves in
WINDOWS = {"clear", "restore", "focus", "minimize", "maximize"}  # not closing: something may be unsaved

_START = re.compile(
    r"^(?:(?:start|begin|activate|engage|initiate|run|enter|launch|turn on|switch to|let's(?: (?:do|have|start))?"
    r"|it's|time for)\s+)?(?:the\s+)?(?P<name>.+?)(?:\s+(?:protocol|mode))?$"
)
_END = re.compile(
    r"^(?:(?:end|stop|exit|leave|finish|cancel|deactivate|turn off|quit)\s+(?:the\s+)?(?P<a>.+?)"
    r"|(?:the\s+)?(?P<b>.+?)\s+(?:is over|is done|off|over))(?:\s+(?:protocol|mode))?$"
)


class Step(BaseModel):
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    optional: bool = False  # not worth a word if there was nothing to do (pausing silence)


class Protocol(BaseModel):
    name: str
    start: list[Step] = Field(default_factory=list)
    end: list[Step] = Field(default_factory=list)
    mood: str = ""
    quiet: bool = False
    once: bool = False  # it happens and is over, and what was on stays on
    offer_for: list[str] = Field(default_factory=list)  # what he's in when she offers it (offers.py)
    careful: bool = False  # she had read something from outside when it was made


def _lights(percent: int) -> Step:
    return Step(
        tool="home_control", arguments={"devices": [LIGHTS], "action": "turn_on", "brightness_percent": percent}
    )


def _windows(do: str) -> Step:
    return Step(tool="desktop_windows", arguments={"do": do}, optional=True)


def _play(what: str) -> Step:
    return Step(tool="spotify_play", arguments={"query": what, "kind": "playlist"})


def _volume(percent: int) -> Step:
    return Step(tool="spotify_control", arguments={"action": "volume", "volume": percent}, optional=True)


def _show(*panels: str) -> list[Step]:
    return [Step(tool="show_on_screen", arguments={"what": p}, optional=True) for p in panels]


_PAUSE = Step(tool="spotify_control", arguments={"action": "pause"}, optional=True)
BUILT_IN = (
    Protocol(
        name="movie night",
        start=[_lights(10), _PAUSE, _windows("clear")],
        end=[_lights(80), _windows("restore")],
        mood="They're watching something. A few quiet words when asked, no jokes over the dialogue, no spoilers.",
        quiet=True,
        offer_for=[
            "netflix",
            "disney+",
            "hulu",
            "hbo max",
            "prime video",
            "apple tv",
            "crunchyroll",
            "plex",
            "stremio",
            "vlc",
            "mpc-hc",
        ],
    ),
    Protocol(
        name="focus",
        start=[
            _lights(100),
            Step(tool="spotify_play", arguments={"query": "deep focus", "kind": "playlist"}),
            _windows("clear"),
        ],
        end=[_PAUSE, _windows("restore")],
        mood="They're concentrating. Answer in one short sentence, straight to the point, no banter.",
        quiet=True,
    ),
    Protocol(
        name="game time",
        start=[_lights(30), _PAUSE, Step(tool="desktop_open", arguments={"kind": "app", "target": "Steam"})],
        end=[_lights(80)],
        mood="They're playing. A few words at most, dry and quick, like a good teammate. Never in the way.",
        quiet=True,
        offer_for=[ANY_GAME, "minecraft", "roblox"],
    ),
    Protocol(
        name="work time",
        start=[_lights(100), _windows("clear"), *_show("day")],
        end=[_windows("restore")],
        mood="They're working. Be brisk and useful, and point out what's next when it helps.",
        offer_for=[
            "code",
            "cursor",
            "devenv",
            "idea64",
            "pycharm64",
            "webstorm64",
            "rider64",
            "studio64",
            "excel",
            "winword",
            "powerpnt",
        ],
    ),
    Protocol(
        name="wind down",
        start=[_lights(25), _play("calm evening"), _volume(30), _windows("clear")],
        end=[_PAUSE, _lights(80), _windows("restore")],
        mood="The day is over. Soft and unhurried, no work unless they bring it up.",
        quiet=True,
    ),
    Protocol(
        name="house party",
        start=[_lights(100), _play("party hits"), _volume(75), _windows("clear")],
        end=[_PAUSE, _windows("restore")],
        mood="There's a party. Playful and quick. Others are listening, so nothing personal.",
    ),
    Protocol(
        name="rise and shine",
        start=[_lights(80), _play("morning energy"), _volume(40), *_show("day", "habits")],
        end=[_PAUSE],
        mood="They're just getting up. Warm, short, a little cheeky.",
    ),
    Protocol(name="status report", start=_show("day", "habits", "pc"), once=True),
    Protocol(name="clean slate", start=[_windows("clear"), _PAUSE], once=True),
    Protocol(
        name="close up shop",
        start=[
            _PAUSE,
            _windows("clear"),
            Step(tool="home_control", arguments={"devices": [LIGHTS], "action": "turn_off"}),
        ],
        once=True,
    ),
    Protocol(name="i'm home", start=[_lights(80), *_show("day")], once=True),
)


def describe(step: Step) -> str:
    """A step in a few words, for a list."""
    a = step.arguments
    match step.tool:
        case "home_control":
            what = " and ".join(str(d) for d in a.get("devices") or [])
            level = a.get("brightness_percent", a.get("temperature"))
            sign = "%" if "brightness_percent" in a else "°"
            action = str(a.get("action", "")).replace("_", " ")
            return f"{action.capitalize()} {what}" + (f" at {level}{sign}" if level is not None else "")
        case "spotify_play":
            return f"Play {a.get('query', 'music')}"
        case "spotify_control":
            return f"Music: {str(a.get('action', '')).replace('_', ' ')}"
        case "desktop_open":
            return f"Open {a.get('target', '')}"
        case "show_on_screen":
            return f"Show {PANELS.get(str(a.get('what')), 'a panel')}"
        case _:
            words = {"clear": "Clear the windows away", "restore": "Bring the windows back"}
            do = str(a.get("do", ""))
            return words.get(do, f"{do.capitalize()} {a.get('window', '')}".strip())


def key_of(name: str) -> str:
    """How a name is kept and compared: lower case, words only."""
    return " ".join(re.findall(r"[\w']+", name.replace("\u2019", "'").casefold()))[:MAX_NAME].strip()


class Protocols:
    def __init__(
        self,
        factory: sessionmaker[Session],
        redis: Redis,
        *,
        lights: Callable[[], Awaitable[list[str]]],
        on_change: Callable[[str | None], None] = lambda name: None,
        on_moment: Callable[[str], None] = lambda name: None,
        on_event: Callable[[ToolEvent], None] = lambda event: None,
    ) -> None:
        """`on_change` hears which one is on now, `on_moment` one that's over at once.
        `on_event` gets what its steps do, a question above all."""
        self._factory = factory
        self._redis = redis
        self._lights = lights
        self._on_change = on_change
        self._on_moment = on_moment
        self._on_event = on_event
        self.tools: ToolExecutor | None = None  # set once the tools exist; some of them are ours
        self.offers: Offers | None = None  # likewise

    async def every(self) -> list[Protocol]:
        def read() -> dict[str, str]:
            with transaction(self._factory) as session:
                return prompts_repo.kept(session, KEPT)

        found: dict[str, Protocol] = {p.name: p for p in BUILT_IN}
        for name, text in (await asyncio.to_thread(read)).items():
            try:
                found[name] = Protocol.model_validate_json(text)
            except ValidationError:  # a built-in one that was removed is kept as nothing
                found.pop(name, None)
        return sorted(found.values(), key=lambda p: p.name)

    async def active(self) -> Protocol | None:
        kept = await self._redis.get(_ACTIVE)
        return Protocol.model_validate_json(kept) if kept else None

    async def quiet(self) -> bool:
        active = await self.active()
        return active is not None and active.quiet

    async def phrases(self) -> list[str]:
        """What the room may take as meant for her without her name. One common word is too easily part of a film."""
        names = [p.name for p in await self.every() if " " in p.name]
        active = await self.active()
        return [*names, *([f"end {active.name}", NORMAL] if active is not None else [])]

    async def wanted(self, text: str) -> Callable[[ToolContext], Awaitable[str]] | None:
        """What to do if that was the name of one, or the end of the one that's on. The whole sentence has to be it."""
        if self.offers is not None and (answer := self.offers.answered(text)) is not None:
            return answer
        said = plain(text.replace("\u2019", "'"))
        if not said or len(said) > 2 * MAX_NAME:
            return None
        active = await self.active()
        if active is not None:
            ending = _END.match(said)
            if said == NORMAL or (ending is not None and key_of(ending["a"] or ending["b"]) == active.name):
                return self.end
        names = {p.name for p in await self.every()}
        starting = _START.match(said)
        for name in (said, starting["name"] if starting else ""):
            if (name := key_of(name)) in names:
                return lambda ctx, name=name: self.begin(name, ctx)  # type: ignore[misc]
        return None

    async def begin(self, name: str, ctx: ToolContext) -> str:
        protocol = {p.name: p for p in await self.every()}.get(key_of(name))
        if protocol is None:
            raise ToolFailure("There's no protocol by that name.")
        if protocol.once:
            self._on_moment(protocol.name)
        else:
            await self._redis.set(_ACTIVE, protocol.model_dump_json(), ex=int(LASTS.total_seconds()))
            self._on_change(protocol.name)  # the screens change with the room, not after it
        steps = protocol.start
        if self.offers is not None:
            if self.offers.suits(protocol):  # he's in it already: nothing may open over the game
                steps = [s for s in steps if s.tool != "desktop_open"]
            await self.offers.begun(protocol)
        failed = await self._run(steps, protocol, ctx)
        return _said(f"{protocol.name.capitalize()}.", failed)

    async def end(self, ctx: ToolContext, *, by_itself: bool = False) -> str:
        """`by_itself`: he has moved on, so the windows stay as he has them now."""
        active = await self.active()
        await self._redis.delete(_ACTIVE)
        self._on_change(None)
        if active is None:
            return "There's none on."
        steps = [s for s in active.end if not (by_itself and s.tool == "desktop_windows")]
        return _said("Back to normal.", await self._run(steps, active, ctx))

    async def save(self, protocol: Protocol, ctx: ToolContext) -> None:
        for step in [*protocol.start, *protocol.end]:
            self._check(step)

        def keep() -> None:
            with transaction(self._factory) as session:
                config = config_repo.get_config(session)
                if config is not None and (config.privacy_mode or config.mode in mode_repo.UNREMEMBERED):
                    raise ToolFailure("Private mode is on, so nothing is kept.")
                kept = prompts_repo.kept(session, KEPT)
                if protocol.name not in kept and len(kept) >= MAX_KEPT:
                    raise ToolFailure(f"There are already {MAX_KEPT}. One has to go first.")
                prompts_repo.put_kept(session, KEPT, protocol.name, protocol.model_dump_json(), at=ctx.now)

        await asyncio.to_thread(keep)

    async def remove(self, name: str, ctx: ToolContext) -> bool:
        name = key_of(name)
        if name not in {p.name for p in await self.every()}:
            return False

        def drop() -> None:
            with transaction(self._factory) as session:
                prompts_repo.remove_kept(session, KEPT, name)
                if any(p.name == name for p in BUILT_IN):
                    prompts_repo.put_kept(session, KEPT, name, "", at=ctx.now)

        await asyncio.to_thread(drop)
        return True

    def _check(self, step: Step) -> None:
        spec = self.tools.registry.get(step.tool) if self.tools is not None else None
        if spec is None or step.tool not in STEPS:
            raise ToolFailure(f"A step can only be one of: {', '.join(STEPS)}.")
        if (problem := invalid_arguments(spec, step.arguments)) is not None:
            raise ToolFailure(f"The arguments of {step.tool} don't fit: {problem}")
        if step.tool == "show_on_screen" and step.arguments.get("what") not in PANELS:
            raise ToolFailure(f"A protocol can only show {', '.join(PANELS)}.")
        if step.tool == "desktop_windows" and step.arguments.get("do") not in WINDOWS:
            raise ToolFailure(f"With windows a protocol can only {', '.join(sorted(WINDOWS))}.")

    async def _run(self, steps: list[Step], protocol: Protocol, ctx: ToolContext) -> list[str]:
        """Everything at once, but what belongs together in order. What didn't work, in words."""
        if self.tools is None:
            return []

        def read() -> dict[str, ToolGroup]:
            with transaction(self._factory) as session:
                return tool_repo.tool_groups(session)

        tools, groups = self.tools, await asyncio.to_thread(read)
        offered = tools.registry.offerable(groups)
        together: dict[str, list[Step]] = {}
        for step in steps:
            spec = tools.registry.get(step.tool)
            if spec is not None and step.tool in STEPS and step.tool in offered:  # no lamps yet: not a failure
                together.setdefault(spec.group, []).append(step)
        failed: list[str] = []

        async def in_order(steps: list[Step]) -> None:
            for step in steps:
                if not await self._do(tools, step, protocol, ctx, groups, offered) and not step.optional:
                    failed.append(STEPS[step.tool])

        await asyncio.gather(*(in_order(steps) for steps in together.values()))
        return list(dict.fromkeys(failed))

    async def _do(
        self,
        tools: ToolExecutor,
        step: Step,
        protocol: Protocol,
        ctx: ToolContext,
        groups: dict[str, ToolGroup],
        offered: list[str],
    ) -> bool:
        arguments = step.arguments
        if step.tool == "home_control" and arguments.get("devices") == [LIGHTS]:
            try:
                arguments = {**arguments, "devices": await self._lights()}
            except ToolFailure:
                return False
            if not arguments["devices"]:
                return True
        own = ToolContext(ctx.session_id, ctx.now, ctx.timezone, ctx.location)
        if protocol.careful:
            own.read_outside.add(MARK)
        call, worked = ToolUse(f"protocol_{uuid4().hex}", step.tool, arguments), False
        async for event in tools.run(call, ctx=own, groups=groups, offered=offered, turn_started=ctx.now):
            if isinstance(event, ToolOutcome):
                worked = not event.is_error
            else:
                self._on_event(event)
        return worked


def _mark(ctx: ToolContext, *shown: Protocol | None) -> None:
    """Words that came from outside when they were kept are still from outside when they're read back."""
    if any(p is not None and p.careful for p in shown):
        ctx.read_outside.add(MARK)


def _said(done: str, failed: list[str]) -> str:
    return f"{done[:-1]}, but {' and '.join(failed)} didn't work." if failed else done


def protocol_tools(protocols: Protocols) -> list[ToolSpec]:
    async def named(args: dict[str, Any]) -> str:
        """The one that's meant, also by a part of its name."""
        wanted, names = key_of(str(args["name"])), [p.name for p in await protocols.every()]
        near = [n for n in names if wanted and (wanted in n or n in wanted)]
        if wanted in names or len(near) == 1:
            return wanted if wanted in names else near[0]
        raise ToolFailure(f"There's no protocol by that name. There are: {', '.join(names) or 'none'}.")

    async def run(args: dict[str, Any], ctx: ToolContext) -> str:
        if args["do"] == "end":
            return await protocols.end(ctx)
        said = await protocols.begin(await named(args), ctx)
        _mark(ctx, await protocols.active())
        return said

    async def show(args: dict[str, Any], ctx: ToolContext) -> str:
        every = await protocols.every()
        _mark(ctx, *every)
        return "\n".join(json.dumps(p.model_dump(exclude={"careful"})) for p in every) or "None."

    async def save(args: dict[str, Any], ctx: ToolContext) -> str:
        if not (name := key_of(str(args["name"]))):
            raise ToolFailure("It needs a name.")
        _mark(ctx, *(p for p in await protocols.every() if p.name == name))
        given = {**args, "name": name, "mood": one_line(str(args.get("mood") or "")), "careful": bool(ctx.read_outside)}
        await protocols.save(Protocol.model_validate(given), ctx)
        return f'Saved. Saying "{name}" starts it.' + ("" if " " in name else " In the room, with your name first.")

    async def remove(args: dict[str, Any], ctx: ToolContext) -> str:
        await protocols.remove(await named(args), ctx)
        return "Gone."

    name = {"type": "string", "minLength": 1, "maxLength": MAX_NAME, "pattern": r"\w"}
    step = {
        "type": "object",
        "properties": {
            "tool": {"type": "string", "enum": list(STEPS)},
            "arguments": {"type": "object", "description": "Exactly as that tool takes them"},
            "optional": {"type": "boolean", "description": "True if it doesn't matter when it fails"},
        },
        "required": ["tool", "arguments"],
        "additionalProperties": False,
    }
    steps = {"type": "array", "items": step, "maxItems": MAX_STEPS}

    def tool(name: str, description: str, schema: dict[str, Any], handler: Any, activity: str, **more: Any) -> ToolSpec:
        return ToolSpec(
            name=name,
            group=GROUP,
            description=description,
            input_schema=schema,
            handler=handler,
            activity=activity,
            **more,
        )

    changes = {"writes": True, "act_then_tell": True}
    return [
        tool(
            "protocol_run",
            "Start or end a protocol: one name that sets lights, music, windows and your manner together, like movie "
            "night or focus. An unknown name gets you the list.",
            {
                "type": "object",
                "properties": {"name": name, "do": {"type": "string", "enum": ["start", "end"]}},
                "required": ["name", "do"],
            },
            run,
            "Setting things up",
            timeout_s=60,
            **changes,
        ),
        tool(
            "protocols_show",
            "Every protocol with its steps. Look here before changing one.",
            {"type": "object", "properties": {}},
            show,
            "Looking at the protocols",
            outside=False,
        ),
        tool(
            "protocol_save",
            "Make a protocol, or replace the one with that name, when they describe how things should be for something "
            f'they do ("when I say game time..."). For every light use the device "{LIGHTS}". Give end the steps that '
            "undo start, like restore after clear. "
            "show_on_screen can show day, habits or pc. With offer_for you ask by yourself whether to start it when "
            "they open one of those.",
            {
                "type": "object",
                "properties": {
                    "name": name,
                    "start": steps,
                    "end": steps,
                    "mood": {"type": "string", "maxLength": 200, "description": "How you are meanwhile, to yourself"},
                    "quiet": {"type": "boolean", "description": "No remarks of your own while it's on"},
                    "once": {"type": "boolean", "description": "It only does its steps; nothing stays on"},
                    "offer_for": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 2, "maxLength": 40},
                        "maxItems": 15,
                        "description": f'Programs or sites it goes with, like "notion", or "{ANY_GAME}"',
                    },
                },
                "required": ["name", "start"],
            },
            save,
            "Writing that protocol down",
            wary=True,
            **changes,
        ),
        tool(
            "protocol_remove",
            "Remove a protocol for good, when they ask.",
            {"type": "object", "properties": {"name": name}, "required": ["name"]},
            remove,
            "Dropping that protocol",
            wary=True,
            **changes,
        ),
    ]
