"""Seeing Zach in his room (ADR 0035).

The vision service says that something changed. If he's alone, one picture is fetched and shown to Claude, which says in
a few words what he's up to and whether it's worth a remark. The picture is gone after that; the words stay for a day.
With someone else there nothing is fetched, and she doesn't speak up by herself (companion.py asks `company`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, Field
from redis.asyncio import Redis

from thea_agent.channels.base import ChannelKind
from thea_agent.channels.eyes import EyesUnavailable
from thea_agent.channels.live import LiveEyes, LiveFeed
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime import switches
from thea_agent.runtime.companion import MAX_REMARK_CHARS, Companion, Matters, Situation, quiet_hours
from thea_agent.runtime.context_builder import ClaudeRequest, LiveContext, build_request, clean_awareness_text
from thea_agent.runtime.persona_guard import find_banned
from thea_agent.runtime.prompt_loader import load_layers
from thea_agent.runtime.reflexes import Reflex, plain
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolOutput, ToolSpec
from thea_contracts import EyesStatus, Still, VisionEvent
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo
from thea_db.repositories.config_repo import ConfigSnapshot

logger = logging.getLogger(__name__)

GROUP = "herself"
EVERY_S = 30.0
LENT_FOR = timedelta(seconds=90)  # hand control says again that it needs the camera; a closed window doesn't
LOOKS_A_DAY = 40
BETWEEN_LOOKS = timedelta(seconds=90)
SETTLE_S = 2.0  # through the door first
AGAIN_S, TRIES = 2.0, 3
MAX_TOKENS = 300
GAPS: dict[Matters, timedelta] = {
    "aside": timedelta(minutes=20),
    "helpful": timedelta(minutes=3),
    "urgent": timedelta(0),
}
NOTES, NOTES_KEPT = "eyes:notes", 24
NOTES_FOR = timedelta(days=1)
RECENT, SHOWN = timedelta(hours=4), 4
MAX_NOTE = 160
HAPPENED = {
    "came": "They just came into view.",
    "changed": "They seem to be wearing something else.",
    "holding": "They picked something up.",
    "moved": "They got up, sat down or went to another spot.",
}
_OFF = re.compile(
    r"(?:close|shut) your eyes|(?:turn|switch|shut) (?:off (?:the|your|my) (?:web)?cam(?:era)?"
    r"|(?:the|your|my) (?:web)?cam(?:era)? off)|(?:web)?cam(?:era)? off|stop (?:watching|looking at) me"
)
_ON = re.compile(
    r"open your eyes|(?:turn|switch) (?:on (?:the|your|my) (?:web)?cam(?:era)?|(?:the|your|my) (?:web)?cam(?:era)? on)"
    r"|(?:web)?cam(?:era)? on"
)


class Sight(BaseModel):
    alone: bool = Field(description="False if there's any sign of a second person")
    doing: str = Field(default="", description="A few words, or empty")
    wearing: str = Field(default="", description="A few words, or empty")
    carrying: str = Field(default="", description="A few words, or empty")
    mood: str = Field(default="", description="A word or two, or empty if it doesn't show")
    matters: Matters = Field(default="nothing", description="How much what you'd say matters right now")
    text: str = Field(default="", description="What you say, one or two short sentences, or empty")

    @property
    def note(self) -> str:
        parts = [self.doing, self.wearing and f"wearing {self.wearing}", self.carrying and f"with {self.carrying}"]
        parts.append(self.mood and f"seems {self.mood}")
        return clean_awareness_text(", ".join(p for p in parts if p), MAX_NOTE)


class Camera(Protocol):
    async def watch(self, on: bool) -> EyesStatus: ...
    async def look(self) -> Still | None: ...


@dataclass(frozen=True)
class SeenNote:
    at: datetime
    text: str


@cache
def _instructions() -> str:
    return (Path(__file__).parent / "prompts" / "eyes.md").read_text(encoding="utf-8").strip()


class Eyes:
    def __init__(
        self,
        companion: Companion,
        redis: Redis,
        llm: StructuredLLM,
        camera: Camera,
        live: LiveFeed,
        *,
        due: Callable[[datetime], Awaitable[bool]],
        clock: Callable[[], datetime],
        knows: Callable[[datetime], Awaitable[list[str]]] | None = None,
    ) -> None:
        """`due`: he was away and is about to hear what he missed, so that's what she says.
        `knows`: what's coming up and the weather, for what he's wearing to fit or not."""
        self._companion, self.redis, self._llm, self._camera, self._live = companion, redis, llm, camera, live
        self._due, self._clock, self._knows = due, clock, knows
        self.settle_s, self.again_s = SETTLE_S, AGAIN_S
        self.on = self.watching = self.present = self.company = False
        self.problem: str | None = None
        self._asked: bool | None = None  # what the camera service was last told
        self._open = False  # she may see right now: switched on, active, and the camera isn't lent
        self._lent_at: datetime | None = None
        self._looked_at: datetime | None = None
        self._looking: asyncio.Task[None] | None = None
        self._one = asyncio.Lock()
        self._published: tuple[bool, bool, str | None] | None = None
        companion.eyes = self

    # Whether they're open

    async def run(self) -> None:
        while True:
            try:
                await self.refresh()
            except Exception as err:
                logger.warning("couldn't look after the camera (%s)", type(err).__name__)
            await asyncio.sleep(EVERY_S)

    async def close(self) -> None:
        self._stop_looking()
        if self._looking is not None:
            await asyncio.gather(self._looking, return_exceptions=True)

    async def settled(self) -> None:
        if self._looking is not None:
            await asyncio.gather(self._looking, return_exceptions=True)

    async def switch(self, on: bool) -> None:
        def save() -> None:
            with transaction(self._companion.factory) as session:
                switches.switch(session, switches.EYES, on, at=self._clock())

        await asyncio.to_thread(save)
        await self.refresh()

    async def lend(self, using: bool) -> None:
        """Hand control needs the camera, or is done with it."""
        self._lent_at = self._clock() if using else None
        await self.refresh()

    async def refresh(self) -> None:
        async with self._one:
            self.on, allowed = await asyncio.to_thread(self._allowed)
            lent = self._lent_at is not None and self._clock() - self._lent_at < LENT_FOR
            self._open = allowed and not lent
            if not self._open:
                self._stop_looking()
                self.present = False
                if not lent:  # whoever was here still is, while his hands have the camera
                    self.company = False
            if not self.on and not self._asked:  # never in use, so no mode switch waits for it
                self.watching, self.problem = False, None
                self._tell_screens()
                return
            try:
                status = await self._camera.watch(self._open)
                self._asked = self._open
            except EyesUnavailable as err:
                self.watching, self.present, self.problem = False, False, str(err) if self.on else None
            else:
                self.watching, self.problem = status.watching, status.problem
                if self._open and status.watching:
                    self.present, self.company = status.present, status.company
            self._tell_screens()

    def _tell_screens(self) -> None:
        shown = (self.on, self.watching, self.problem)
        if shown != self._published:
            self._published = shown
            self._live.publish(LiveEyes(on=self.on, watching=self.watching, problem=self.problem))

    def _allowed(self) -> tuple[bool, bool]:
        with transaction(self._companion.factory) as session:
            config = config_repo.get_config(session)
            on = switches.is_on(session, switches.EYES)
        return on, on and config is not None and config.mode == mode_repo.ACTIVE and not config.privacy_mode

    def _stop_looking(self) -> None:
        if self._looking is not None:
            self._looking.cancel()

    # What happens in front of them

    def saw(self, event: VisionEvent) -> None:
        if not self._open:
            return
        if event.label == "company":
            self.company = True
            self._stop_looking()
            return
        if event.label == "left":
            self.present = False
            self._stop_looking()
            return
        if event.label == "alone":
            self.company = False
            if self.present:  # what had to wait
                self._companion.here_again()
            return
        self.present = True
        if self.company:  # the camera service refuses too; neither relies on the other
            return
        came = event.label == "came" or (self._looking is not None and not self._looking.done() and self._coming)
        self._coming = came
        self._stop_looking()
        self._looking = asyncio.create_task(self._look(event, came=came))

    _coming = False  # he's just in, and she hasn't said hello

    async def _look(self, event: VisionEvent, *, came: bool) -> None:
        try:
            await asyncio.sleep(self.settle_s)
            due = came and await self._due(self._clock())
            await self._consider(event, silent=due)
        except Exception as err:  # nobody waits for this; type only, never what was seen
            logger.warning("couldn't make sense of what she saw (%s)", type(err).__name__)
        self._coming = False
        if came:
            self._companion.here_again()

    async def _consider(self, event: VisionEvent, *, silent: bool) -> None:
        if self._looked_at is not None:
            wait = (self._looked_at + BETWEEN_LOOKS - self._clock()).total_seconds()
            if wait > 0:
                await asyncio.sleep(wait)
        config = await asyncio.to_thread(self._config)
        if config is None or quiet_hours(config, self._clock()) or not config.fast_model:
            return
        still = await self._still()
        if still is None or not await self._companion.one_more("looks", LOOKS_A_DAY, config, self._clock()):
            return
        now = self._looked_at = self._clock()
        situation = None if silent else await self._companion.situation(now)
        request = await self._request(config, situation, event, still, now)
        sight = await self._ask(request, config.fast_model)
        if sight is None or not sight.alone or self.company or not self._open:
            return
        await self._keep(sight.note, now)
        if situation is None or not _worth(sight):
            return
        if config.default_model and config.default_model != config.fast_model:
            sight = await self._ask(request, config.default_model)
        if sight is None or not sight.alone or not _worth(sight) or self.company or not self._open:
            return
        companion, kind = self._companion, "sight" if sight.matters == "aside" else sight.matters
        if await companion.busy() or not await companion.may_speak(now, GAPS[sight.matters]):
            return
        if sight.matters != "urgent" and not await companion.reception.allows(kind, now):
            return
        text = " ".join(sight.text.split())
        await companion.bring_up(text, kind, config, now, outside=True, aloud=sight.matters == "urgent")

    async def _still(self) -> Still | None:
        """He may be turning around, or half out of the picture."""
        for turn in range(TRIES):
            if turn:
                await asyncio.sleep(self.again_s)
            try:
                if (still := await self._camera.look()) is not None:
                    return still
            except EyesUnavailable:
                return None
        return None

    def _config(self) -> ConfigSnapshot | None:
        with transaction(self._companion.factory) as session:
            return config_repo.get_config(session)

    async def _ask(self, request: ClaudeRequest, model: str) -> Sight | None:
        try:
            return await self._llm.structured(request, model=model, max_tokens=MAX_TOKENS, output_format=Sight)
        except LLMUnavailable as err:
            logger.warning("couldn't see: %s", err)
            return None

    async def _request(
        self, config: ConfigSnapshot, situation: Situation | None, event: VisionEvent, still: Still, now: datetime
    ) -> ClaudeRequest:
        def layers() -> Any:
            with transaction(self._companion.factory) as session:
                return load_layers(session, ["proactive"])

        def fenced(tag: str, lines: list[str]) -> list[str]:
            return [f"<{tag}>", *(f"- {clean_awareness_text(line)}" for line in lines), f"</{tag}>"] if lines else []

        talk = (
            [f"{'You' if t.role == 'assistant' else 'Them'}: {t.content}" for t in situation.turns] if situation else []
        )
        near = ", ".join(sorted({*event.holding, *still.holding}))
        words = [
            _instructions(),
            HAPPENED.get(event.label, ""),
            *([f"The camera thinks there's a {near} with them. It's often wrong."] if near else []),
            *fenced("before", list(await self.seen(now))),
            *fenced("known", await self._knows(now) if self._knows is not None and situation else []),
            *fenced("conversation", talk),
            *fenced("said", self._companion.remarks),
        ]
        live = LiveContext(
            now=now,
            timezone=config.timezone,
            location=config.location,
            known=situation.known if situation else (),
        )
        text = "\n".join(w for w in words if w)
        used = situation.layers if situation else await asyncio.to_thread(layers)
        request = build_request(used, ChannelKind.DESKTOP, live, history=[], user_message=text)
        source = {"type": "base64", "media_type": "image/jpeg", "data": still.image}
        content = [{"type": "image", "source": source}, {"type": "text", "text": text}]
        return replace(request, messages=[{"role": "user", "content": content}])

    # What stays

    async def _keep(self, text: str, now: datetime) -> None:
        if not text:
            return
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.lpush(NOTES, json.dumps({"at": now.isoformat(), "text": text}))
            pipe.ltrim(NOTES, 0, NOTES_KEPT - 1)
            pipe.expire(NOTES, NOTES_FOR)
            await pipe.execute()

    async def notes(self) -> list[SeenNote]:
        """Newest first."""
        kept = [json.loads(str(row)) for row in await self.redis.lrange(NOTES, 0, -1)]
        found = [SeenNote(datetime.fromisoformat(row["at"]), row["text"]) for row in kept]
        return [n for n in found if self._clock() - n.at < NOTES_FOR]

    async def seen(self, now: datetime) -> tuple[str, ...]:
        """For the conversation: the last hours, newest last. Nothing while her eyes are off."""
        if not self.on:
            return ()
        recent = [n for n in await self.notes() if timedelta(0) <= now - n.at < RECENT][:SHOWN]
        return tuple(f"{_ago(now - n.at)}: {n.text}" for n in reversed(recent))

    async def forget(self) -> None:
        await self.redis.delete(NOTES)

    # Asked for

    async def show(self) -> Still:
        if not self.on:
            raise ToolFailure("Your camera is switched off. He can say 'open your eyes' or switch it on in Settings.")
        if self.company:
            raise ToolFailure("Someone else is there, so no picture is taken. That's his own rule.")
        if not self._open:
            raise ToolFailure("The camera is being used for hand control, or you're not in active mode.")
        still = await self._still()
        if still is None or self.company or not self._open:
            raise ToolFailure(self.problem or "You can't see just him right now. He may be out of the picture.")
        return still

    def reflex(self, text: str) -> Reflex | None:
        """Closing her eyes mustn't depend on a model."""
        said = plain(text)
        for pattern, on, reply in ((_OFF, False, "Eyes closed."), (_ON, True, "Eyes open.")):
            if pattern.fullmatch(said):
                return Reflex(reply, perform=self._by_voice(on, reply))
        return None

    def _by_voice(self, on: bool, reply: str) -> Callable[[ToolContext], Awaitable[str]]:
        async def perform(ctx: ToolContext) -> str:
            await self.switch(on)
            return f"I tried. {self.problem}" if on and self.problem else reply

        return perform


def _worth(sight: Sight) -> bool:
    text = " ".join(sight.text.split())
    return sight.matters != "nothing" and 0 < len(text) <= MAX_REMARK_CHARS and not find_banned(text)


def _ago(gone: timedelta) -> str:
    minutes = round(gone / timedelta(minutes=1))
    if minutes < 2:
        return "just now"
    return f"{minutes} min ago" if minutes < 60 else f"{round(minutes / 60)} h ago"


def eyes_tools(eyes: Eyes) -> list[ToolSpec]:
    async def look(args: dict[str, Any], ctx: ToolContext) -> str:
        still = await eyes.show()
        return ToolOutput("What the camera in his room sees right now. Never mention his body or looks.", still.image)

    return [
        ToolSpec(
            name="look_at_them",
            group=GROUP,
            description=(
                "See Zach through the camera in his room, right now: when he asks how he looks, what he's holding, "
                "whether something fits, or to look at something he's showing you. Not for the PC's screen."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=look,
            outside=True,
            timeout_s=15.0,
            activity="Having a look",
        )
    ]
