"""She sees what Zach is doing and offers the protocol that goes with it: a game starts, "Game time?" (ADR 0033).

The desktop app says which window he's in and whether it's a game. What goes with what stands in the protocols
themselves (`offer_for`), so no model is asked. A yes in the next two minutes starts it, said or typed: it goes the way
of every protocol, through the turn loop. Each is offered once a day at most, and three in a row that weren't taken end
it until he starts that one himself. Titles are looked at here and forgotten; only the protocol's name is kept.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from random import Random
from zoneinfo import ZoneInfo

from thea_agent.channels.live import LiveFeed, LiveOfferOver
from thea_agent.runtime import switches
from thea_agent.runtime.answers import meaning
from thea_agent.runtime.companion import Companion, Situation
from thea_agent.runtime.protocols import ANY_GAME, BUILT_IN, Protocol, Protocols
from thea_agent.tools.registry import ToolContext
from thea_db.db import transaction
from thea_db.repositories import config_repo, prompts_repo

logger = logging.getLogger(__name__)

KIND = "offer"  # what reception.py learns it as
KEPT = "offer"
DWELL_S = 8.0
RETRY_S = 20.0
TRIES = 30  # for ten minutes; after that he's long since settled in
OPEN_FOR = timedelta(minutes=2)
LEFT_S = 10 * 60.0  # a look at something else isn't the end of the game
GIVE_UP_AFTER = 3
SHORTEST = 3  # letters, before the beginning of a program's name is enough

_ASK = ("Want {name}?", "{Name}?", "Shall I set up {name}?", "This looks like {name}. Should I?")
_FINE = ("As you were.", "Fair enough.", "Suit yourself.")
_SEGMENTS = re.compile(r"\s+[-|\u2013\u2014\u2022\u00b7]\s+|:\s+")
_COUNTER = re.compile(r"^\(\d+\+?\)\s*")
_VERSION = re.compile(r"[*\s]+v?\d[\d.]*$")  # "Minecraft 1.21"

Perform = Callable[[ToolContext], Awaitable[str]]


@dataclass(frozen=True)
class Front:
    app: str
    title: str
    game: bool = False


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _letters(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def belongs(protocol: Protocol, front: Front) -> bool:
    """Whether that's what he's in: by the program's name, or a part of the title that is exactly the word, the way
    sites and programs sign theirs. A headline about Netflix isn't Netflix."""
    program = _letters(front.app.casefold().removesuffix(".exe"))
    if not program:
        return False
    parts = {_VERSION.sub("", p.strip()).casefold() for p in _SEGMENTS.split(_COUNTER.sub("", front.title))}
    opened = [str(s.arguments.get("target", "")) for s in protocol.start if s.tool == "desktop_open"]
    for word in (*protocol.offer_for, *opened):
        word = word.strip().casefold()
        if word == ANY_GAME:
            if front.game:
                return True
            continue
        short = _letters(word)
        if word in parts or program == short or (len(short) >= SHORTEST and program.startswith(short)):
            return True
    return False


class Offers:
    def __init__(
        self,
        companion: Companion,
        protocols: Protocols,
        live: LiveFeed,
        *,
        clock: Callable[[], datetime] = _utc_now,
        rng: Random | None = None,
    ) -> None:
        self._companion = companion
        self._protocols = protocols
        self._live = live
        self._clock = clock
        self._rng = rng or Random()  # noqa: S311 -- only picks the words
        self.dwell_s, self.retry_s, self.left_s = DWELL_S, RETRY_S, LEFT_S
        self._front: Front | None = None
        self._offered: str | None = None
        self._until: datetime | None = None
        self.extra: Protocol | None = None  # what she's offering, when it's no protocol of its own (routines.py)
        self.held: Callable[[], bool] = lambda: False  # a focus session ends by itself, not by what he's in
        self._with_it: str | None = None  # the quiet one that's on because of what he's in, and ends with it
        self._waiting: asyncio.Task[None] | None = None
        self._leaving: asyncio.Task[None] | None = None
        self._speaking: set[asyncio.Task[bool]] = set()

    @property
    def open(self) -> str | None:
        """What she's asking him about now."""
        if self._offered is not None and self._until is not None and self._clock() > self._until:
            self.drop()
        return self._offered

    def suits(self, protocol: Protocol) -> bool:
        return self._front is not None and belongs(protocol, self._front)

    def saw(self, app: str, title: str, game: bool) -> None:
        self._front = Front(app, title, game) if app or title else None

    def noticed(self, app: str, title: str, game: bool) -> None:
        """What's in front from now on. Empty: he's away, or it's private."""
        self.saw(app, title, game)
        self._stop_waiting()
        if self._front is None:
            self._stay()  # sitting back during a film isn't leaving it
            return
        self._waiting = asyncio.create_task(self._stay_with_it())
        if self._with_it is not None and self._leaving is None:
            self._leaving = asyncio.create_task(self._leave())

    def forget(self) -> None:
        """The app is gone, its access was taken away, or she isn't awake any more."""
        self._stop_waiting()
        self._stay()
        self._front = self._with_it = None
        self.drop()

    async def close(self) -> None:
        tasks = [t for t in (self._waiting, self._leaving, *self._speaking) if t is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def drop(self) -> None:
        if self._offered is not None:
            self._offered = self._until = self.extra = None
            self._live.publish(LiveOfferOver())

    def answers(self, said: str) -> bool:
        """Whether that's a yes or no to what she's asking. Too short to know a voice by, and harmless."""
        return self.open is not None and meaning(said) in ("yes", "no")

    def answered(self, said: str) -> Perform | None:
        """What to do about it. Whatever else he says, the question is off the table."""
        name = self.open
        if name is None:
            return None
        meant = meaning(said)
        if meant == "yes":
            return lambda ctx: self._protocols.begin(name, ctx)
        self.drop()
        if meant != "no":
            return None

        async def fine(ctx: ToolContext) -> str:
            return self._rng.choice(_FINE)

        return fine

    async def begun(self, protocol: Protocol) -> None:
        """One was started, by whatever way."""
        self.drop()
        self._stay()
        self._with_it = protocol.name if protocol.quiet and self.suits(protocol) else None
        await asyncio.to_thread(self._taken, protocol.name)

    async def consider(self) -> bool:
        """One look at what he's in. False: worth another look in a while."""
        front = self._front
        if front is None:
            return True
        active = await self._protocols.active()
        if active is not None:
            if active.quiet and belongs(active, front):
                self._with_it = active.name
                self._stay()
            return True
        protocol = self._matching(front, await self._protocols.every())
        if protocol is None:
            return True
        if await self._companion.busy():
            return False
        now = self._clock()
        situation = await self._companion.situation(now)
        if situation is None:
            return False
        day = now.astimezone(ZoneInfo(situation.config.timezone or "UTC")).date().isoformat()
        untaken = await asyncio.to_thread(self._may, protocol.name, day, switches.OFFERS)
        if untaken is None or self._front != front or self.open is not None:
            return True
        words = self._rng.choice(_ASK).format(name=protocol.name, Name=protocol.name.capitalize())
        await self._ask(protocol, words, situation, day, untaken)
        return True

    async def propose(self, protocol: Protocol, words: str, switch: str) -> bool:
        """Asks for a reason of somebody else's (routines.py). False: not now."""
        if self.open is not None or await self._protocols.active() is not None or await self._companion.busy():
            return False
        now = self._clock()
        situation = await self._companion.situation(now)
        if situation is None:
            return False
        day = now.astimezone(ZoneInfo(situation.config.timezone or "UTC")).date().isoformat()
        untaken = await asyncio.to_thread(self._may, protocol.name, day, switch)
        if untaken is None or self.open is not None:
            return False
        self.extra = protocol
        await self._ask(protocol, words, situation, day, untaken)
        return True

    async def _ask(self, protocol: Protocol, words: str, situation: Situation, day: str, untaken: int) -> None:
        now = self._clock()
        # Counted as not taken until he takes it, so silence needs no clock.
        await asyncio.to_thread(self._keep, protocol.name, day, untaken + 1)
        self._offered, self._until = protocol.name, now + OPEN_FOR
        speaking = asyncio.create_task(
            self._companion.bring_up(words, KIND, situation.config, now, offer=protocol.name)
        )
        self._speaking.add(speaking)
        speaking.add_done_callback(self._speaking.discard)
        # Shielded: he may move on to another window while she's in the middle of the sentence.
        if not await asyncio.shield(speaking):
            self.drop()
        elif self._offered == protocol.name:
            self._until = self._clock() + OPEN_FOR

    @staticmethod
    def _matching(front: Front, every: list[Protocol]) -> Protocol | None:
        """His own come before the ones she brought."""
        fitting = [p for p in every if belongs(p, front)]
        return min(fitting, key=lambda p: p in BUILT_IN, default=None)

    def _may(self, name: str, day: str, switch: str) -> int | None:
        """How many in a row weren't taken. None: not today, or not any more."""
        with transaction(self._companion.factory) as session:
            if not switches.is_on(session, switch):
                return None
            kept = json.loads(prompts_repo.kept(session, KEPT).get(name) or "{}")
        untaken = int(kept.get("untaken", 0))
        return None if kept.get("day") == day or untaken >= GIVE_UP_AFTER else untaken

    def _taken(self, name: str) -> None:
        with transaction(self._companion.factory) as session:
            offered = name in prompts_repo.kept(session, KEPT)
        if offered:
            self._keep(name, "", 0)

    def _keep(self, name: str, day: str, untaken: int) -> None:
        with transaction(self._companion.factory) as session:
            before = json.loads(prompts_repo.kept(session, KEPT).get(name) or "{}")
            kept = json.dumps({"day": day or before.get("day", ""), "untaken": untaken})
            prompts_repo.put_kept(session, KEPT, name, kept, at=self._clock())

    async def _stay_with_it(self) -> None:
        await asyncio.sleep(self.dwell_s)
        for _ in range(TRIES):
            try:
                if await self.consider():
                    return
            except Exception as err:  # nobody waits for this; type only, never the title
                logger.warning("couldn't offer a protocol (%s)", type(err).__name__)
                return
            await asyncio.sleep(self.retry_s)

    async def _leave(self) -> None:
        """He's in something else. If he doesn't come back to it, a quiet one mustn't keep her silent all evening."""
        name = self._with_it
        active = await self._protocols.active()
        if active is None or active.name != name:
            self._with_it = self._leaving = None
            return
        if self.suits(active):
            self._leaving = None
            return
        waited = 0.0
        while waited < self.left_s:
            step = min(5.0, self.left_s)
            await asyncio.sleep(step)
            waited += step
            if self.suits(active):
                self._leaving = None
                return
        try:
            still = await self._protocols.active()
            if still is not None and still.name == name and not self.held():
                await self._protocols.end(await self._context(), by_itself=True)
        except Exception as err:
            logger.warning("couldn't end a protocol (%s)", type(err).__name__)
        self._with_it = self._leaving = None

    async def _context(self) -> ToolContext:
        def read() -> tuple[str | None, str | None]:
            with transaction(self._companion.factory) as session:
                config = config_repo.get_config(session)
                return (config.timezone, config.location) if config else (None, None)

        timezone, location = await asyncio.to_thread(read)
        return ToolContext(session_id=0, now=self._clock(), timezone=timezone, location=location)

    def _stop_waiting(self) -> None:
        if self._waiting is not None:
            self._waiting.cancel()
            self._waiting = None

    def _stay(self) -> None:
        if self._leaving is not None:
            self._leaving.cancel()
            self._leaving = None
