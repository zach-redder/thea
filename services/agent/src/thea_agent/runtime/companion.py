"""What she says unasked about what Zach is doing on the PC (docs/agent-runtime.md#proactivity).

The desktop app says which window he's in and lets her look into it (ADR 0034). Once he has stayed with it for a bit,
the fast model says whether anything in it matters: urgent, helpful, an aside, or nothing, which is the usual answer.
What does is looked at again by the better model before she says a word. The more it matters, the less she waits.
Never over a conversation, a recording, do-not-disturb or a mode that isn't active. What's on the screen is other
people's words as often as his, so the models get it as data, have no tools, and it's neither stored nor logged.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Literal, Protocol
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.channels.live import LiveFeed, LiveRemark
from thea_agent.focus.relevance import BROWSERS, program_of
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime import humor
from thea_agent.runtime.context_builder import (
    ClaudeRequest,
    LiveContext,
    PromptLayers,
    Turn,
    build_request,
    clean_awareness_text,
)
from thea_agent.runtime.humor import Humor
from thea_agent.runtime.loop import CONTINUITY_WINDOW
from thea_agent.runtime.persona_guard import find_banned
from thea_agent.runtime.prompt_loader import load_layers
from thea_agent.runtime.reception import Reception
from thea_db.db import transaction
from thea_db.repositories import config_repo, conversation_repo, mode_repo, record_repo
from thea_db.repositories.config_repo import ConfigSnapshot
from thea_db.session_store import SessionStore
from thea_db.session_store import Turn as StoredTurn

logger = logging.getLogger(__name__)

DWELL_S = 12.0  # passing through a window isn't doing something
RETRY_S = 45.0
BETWEEN_ASKING = timedelta(seconds=75)  # each look costs a model call
LOOK_AGAIN = timedelta(minutes=4)  # a page moves on under the same title
BETWEEN_REMARKS = timedelta(minutes=10)
AFTER_TALKING = timedelta(minutes=1)
A_BREAK = timedelta(minutes=10)
AGAIN_AFTER = timedelta(hours=1)  # an hour at the same thing is news again
ASKED_A_DAY = 150  # at about a twentieth of a cent each
SPOKEN_A_DAY = 12  # said out loud; the voice has a monthly allowance. The rest shows on the screen
TRAIL = 12
TURNS_SHOWN = 6
MAX_TOKENS = 200
WHILE_WORKING = timedelta(minutes=5)  # between two notes in a focus session
PAGE_SHOWN = 8000
ONLY_THE_NAME = "You can't see into this window, only what it's called. That's rarely enough."
_DAY_S = 2 * 24 * 3600


class Remark(BaseModel):
    worth_saying: bool = Field(description="False unless a good friend in the room would really say it")
    text: str = Field(description="The remark, one short sentence, or empty")


MAX_REMARK_CHARS = 240
Matters = Literal["nothing", "aside", "helpful", "urgent"]
GAPS: dict[Matters, timedelta] = {
    "aside": timedelta(minutes=45),
    "helpful": timedelta(minutes=3),
    "urgent": timedelta(0),
}


class Noticed(BaseModel):
    matters: Matters = Field(description="How much it matters to them right now. Usually nothing")
    text: str = Field(description="What you say, one or two short sentences, or empty")


@dataclass(frozen=True)
class Seen:
    app: str
    title: str
    since: datetime
    game: bool = False


@dataclass(frozen=True)
class Situation:
    config: ConfigSnapshot
    layers: PromptLayers
    turns: list[Turn]
    active_since: datetime | None = None
    known: tuple[str, ...] = ()
    humor: Humor = Humor()


def _utc_now() -> datetime:
    return datetime.now(UTC)


@cache
def _instructions(name: str) -> str:
    return (Path(__file__).parent / "prompts" / name).read_text(encoding="utf-8").strip()


def _at_work(task: str, page: str | None) -> list[str]:
    parts = [_instructions("companion_focus.md"), "<task>", clean_awareness_text(task, 600), "</task>"]
    return [*parts, "<page>", clean_awareness_text(page, PAGE_SHOWN), "</page>"] if page else parts


def quiet_hours(config: ConfigSnapshot, now: datetime) -> bool:
    begin, end = config.do_not_disturb_start, config.do_not_disturb_end
    if begin is None or end is None or begin == end:
        return False
    local = now.astimezone(ZoneInfo(config.timezone or "UTC")).time()
    return begin <= local < end if begin < end else local >= begin or local < end


class InRoom(Protocol):
    @property
    def present(self) -> bool: ...
    @property
    def company(self) -> bool: ...


class Companion:
    def __init__(
        self,
        factory: sessionmaker[Session],
        store: SessionStore,
        redis: Redis,
        llm: StructuredLLM,
        live: LiveFeed,
        *,
        say: Callable[[str], Awaitable[bool]],
        note: Callable[[str, str], Awaitable[bool]],
        busy: Callable[[], Awaitable[bool]],
        reception: Reception,
        hushed: Callable[[], Awaitable[bool]] | None = None,
        clock: Callable[[], datetime] = _utc_now,
        glance: Callable[[], Awaitable[str | None]] | None = None,
        knows: Callable[[datetime], Awaitable[list[str]]] | None = None,
    ) -> None:
        """`glance`: a picture of the window he's in, as base64 JPEG, if she may have one.
        `knows`: what's coming up, for what's on the screen to clash with."""
        self._glance = glance
        self._knows = knows
        self.eyes: InRoom | None = None  # the camera in his room (eyes.py)
        self.on_here: Callable[[], None] | None = None  # he's at the PC again (catchup.py)
        self.returning = False  # what he missed comes before anything else she'd bring up
        self.task: Callable[[], Awaitable[str | None]] | None = None  # what a focus session is on (focus/session.py)
        self.page: Callable[[], Awaitable[str | None]] | None = None  # the text of the page he's on
        self._remarks: deque[str] = deque(maxlen=8)
        self.factory = factory
        self.store = store
        self._redis = redis
        self._llm = llm
        self.live = live
        self._say = say
        self._note = note
        self._busy = busy
        self.reception = reception
        self._hushed = hushed
        self._clock = clock
        self.dwell_s, self.retry_s = DWELL_S, RETRY_S
        self._trail: deque[Seen] = deque(maxlen=TRAIL)
        self._considered: dict[tuple[str, str], tuple[datetime, str]] = {}
        self._now: Seen | None = None
        self._last_said: datetime | None = None
        self._last_asked: datetime | None = None
        self._waiting: asyncio.Task[None] | None = None
        self.at_it_since: datetime | None = None  # without a break, for moments.py
        self._left: datetime | None = None

    @property
    def here(self) -> bool:
        return self._now is not None

    @property
    def seen(self) -> Seen | None:
        """The window he's in, as far as she may know."""
        return self._now

    @property
    def in_view(self) -> bool:
        return self.eyes is not None and self.eyes.present

    @property
    def company(self) -> bool:
        """Someone else is in the room."""
        return self.eyes is not None and self.eyes.company

    @property
    def remarks(self) -> list[str]:
        return list(self._remarks)

    def here_again(self) -> None:
        if self.on_here is not None:
            self.on_here()

    async def busy(self) -> bool:
        return await self._busy()

    def saw(self, app: str, title: str, game: bool = False) -> None:
        """What's in front from now on. Empty: he's away, or it's private."""
        if self._now is not None:
            self._trail.append(self._now)
        now, was_here = self._clock(), self.here
        self._now = Seen(app, title, now, game) if app or title else None
        if self.here and not was_here:
            gone = now - self._left if self._left is not None else None
            if gone is None or gone >= A_BREAK:
                self.at_it_since = now
        elif was_here and not self.here:
            self._left = now

    def noticed(self, app: str, title: str, game: bool = False) -> None:
        was_here = self.here
        self.saw(app, title, game)
        if self.here and not was_here and self.on_here is not None:
            self.on_here()
        if self._waiting is not None:
            self._waiting.cancel()
        self._waiting = asyncio.create_task(self._stay_with_it()) if self._now is not None else None

    def forget(self) -> None:
        """The app is gone, its access was taken away, or remarks were switched off."""
        if self._waiting is not None:
            self._waiting.cancel()
            self._waiting = None
        if self.here:
            self._left = self._clock()
        self._now = None
        self._trail.clear()
        self._considered.clear()

    async def close(self) -> None:
        if self._waiting is not None:
            self._waiting.cancel()
            await asyncio.gather(self._waiting, return_exceptions=True)
            self._waiting = None

    async def _stay_with_it(self) -> None:
        await asyncio.sleep(self.dwell_s)
        while True:
            try:
                await self.consider()
            except Exception as err:  # nobody waits for this; type only, never the title
                logger.warning("couldn't think of a remark (%s)", type(err).__name__)
            await asyncio.sleep(self.retry_s)

    async def consider(self) -> bool:
        """One look at what he's doing. True if she said something."""
        now, seen = self._clock(), self._now
        if seen is None or await self._busy():
            return False
        before = self._considered.get((seen.app, seen.title))
        if before is not None and now - before[0] < LOOK_AGAIN:
            return False
        if self._last_asked is not None and now - self._last_asked < BETWEEN_ASKING:
            return False
        task = await self.task() if self.task is not None else None
        situation = await self.situation(now, working=task is not None)
        if situation is None:
            return False
        picture = await self._glance() if self._glance is not None and not seen.game else None
        on_a_page = task is not None and self.page is not None and program_of(seen.app) in BROWSERS
        page = await self.page() if on_a_page and self.page is not None else None
        shown = (picture or "") + (page or "")
        looks = hashlib.sha256(shown.encode()).hexdigest() if shown else ""
        if before is not None and before[1] == looks and (looks or now - before[0] < AGAIN_AFTER):
            return False  # nothing has moved, or there's only the title to go by
        if self._now is not seen or not await self.one_more("asked", ASKED_A_DAY, situation.config, now):
            return False
        self._last_asked = now
        self._considered = {k: v for k, v in self._considered.items() if now - v[0] < AGAIN_AFTER}
        self._considered[(seen.app, seen.title)] = (now, looks)
        extra = _at_work(task, page) if task is not None else []
        found = await self._think(situation, seen, picture, now, extra)
        # Things move on while she thinks.
        if found is None or self._now is not seen or await self._busy():
            return False
        gap = GAPS[found.matters]
        if not await self.may_speak(now, max(gap, WHILE_WORKING) if task is not None and gap else gap):
            return False
        kind = "screen" if found.matters == "aside" else found.matters
        if found.matters != "urgent" and not await self.reception.allows(kind, now):
            return False
        # The window and the calendar were in front of her, and others can write in either.
        return await self.bring_up(
            found.text,
            kind,
            situation.config,
            now,
            outside=True,
            aloud=found.matters == "urgent",
            silent=task is not None,
        )

    async def bring_up(
        self,
        text: str,
        kind: str,
        config: ConfigSnapshot,
        now: datetime,
        *,
        outside: bool = False,
        offer: str | None = None,
        aloud: bool = False,
        silent: bool = False,
    ) -> bool:
        """Out loud if that's all right now, else as a note on the desktop. False: not any more.

        `kind` is what she learns by: whether he answers remarks like it.
        `offer`: the protocol she's asking about. A few words, and useless in silence, so they're always spoken.
        `aloud`: worth it even when she has said enough today. `silent`: only ever as a note."""
        if not await self.keep(text, config, now, outside=outside, offer=offer):
            return False
        if silent or not await self._speak(text, config, now, always=aloud or offer is not None):
            await self._note("THEA", text)
        await self.reception.said(kind, self._clock())  # he can only answer once he has heard it
        return True

    async def keep(
        self, text: str, config: ConfigSnapshot, now: datetime, *, outside: bool = False, offer: str | None = None
    ) -> bool:
        """Something she said by herself: into the conversation and onto every screen. False: not any more."""
        session_id = await asyncio.to_thread(self._save, text, config, now)
        if session_id is None:
            return False
        await self._redis.set("companion:said", now.isoformat(), ex=3600)
        self._last_said = now
        self._remarks.append(text)
        # Without a cached history the next turn reads all of it from the database, this included.
        if await self.store.get_turns(session_id) is not None:
            await self.store.append_turn(session_id, StoredTurn("assistant", text))
        await self.store.set_current(session_id, channel=ChannelKind.DESKTOP.value)
        await self.store.add_remark(session_id, text, outside=outside)
        self.live.publish(LiveRemark(session_id=session_id, text=text, offer=offer))
        return True

    async def situation(self, now: datetime, *, working: bool = False) -> Situation | None:
        """None: not now. With someone else in the room she doesn't bring things up.

        `working`: about the task of a focus session, which keeps everything else quiet."""
        if self.company:
            return None
        if await self.reception.quiet() or (not working and self._hushed is not None and await self._hushed()):
            return None
        return await asyncio.to_thread(self._read, now)

    def _read(self, now: datetime) -> Situation | None:
        with transaction(self.factory) as session:
            config = config_repo.get_config(session)
            if config is None or not wants_remarks(config):
                return None
            convo = conversation_repo.latest_active_conversation(session, now=now, idle=CONTINUITY_WINDOW)
            rows = conversation_repo.list_messages(session, convo.id, limit=TURNS_SHOWN) if convo else []
            if rows and now - rows[-1].created_at < AFTER_TALKING:
                return None
            layers = load_layers(session, ["proactive"])
            turns = [Turn(m.role, m.content) for m in rows]
            return Situation(
                config,
                layers,
                turns,
                mode_repo.since(session),
                record_repo.known(session).lines,
                humor.read(session, now),
            )

    async def may_speak(self, now: datetime, gap: timedelta = BETWEEN_REMARKS) -> bool:
        """Whether her last remark is long enough ago."""
        if self.returning:
            return False
        last = self._last_said
        if last is None and (kept := await self._redis.get("companion:said")):  # said just before a restart
            last = datetime.fromisoformat(str(kept))
        return last is None or now - last >= gap

    async def one_more(self, what: str, most: int, config: ConfigSnapshot, now: datetime) -> bool:
        """Counts one more today, unless that's too many."""
        day = now.astimezone(ZoneInfo(config.timezone or "UTC")).date()
        key = f"companion:{what}:{day}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, _DAY_S)
            count, _ = await pipe.execute()
        return int(count) <= most

    async def _think(
        self, situation: Situation, seen: Seen, picture: str | None, now: datetime, extra: Sequence[str] = ()
    ) -> Noticed | None:
        """The fast model looks at everything; what it finds worth saying, the better one looks at too."""
        config = situation.config
        request = await self._request(situation, seen, picture, now, extra)
        found: Noticed | None = None
        for model in dict.fromkeys(m for m in (config.fast_model, config.default_model) if m):
            try:
                found = await self._llm.structured(request, model=model, max_tokens=MAX_TOKENS, output_format=Noticed)
            except LLMUnavailable as err:
                logger.warning("no remark: %s", err)
                return None
            text = " ".join(found.text.split())
            if extra and found.matters == "aside":  # not while he's working
                return None
            if found.matters == "nothing" or not text or len(text) > MAX_REMARK_CHARS or find_banned(text):
                return None
            found = Noticed(matters=found.matters, text=text)
        return found

    async def _request(
        self, situation: Situation, seen: Seen, picture: str | None, now: datetime, extra: Sequence[str]
    ) -> ClaudeRequest:
        def line(what: Seen, until: datetime) -> str:
            minutes = round((until - what.since).total_seconds() / 60)
            name = clean_awareness_text(f"{what.app.removesuffix('.exe')}: {what.title}")
            return f"- {name} ({minutes} min)" if minutes else f"- {name}"

        def fenced(tag: str, lines: Sequence[str]) -> list[str]:
            return [f"<{tag}>", *(f"- {clean_awareness_text(text)}" for text in lines), f"</{tag}>"] if lines else []

        ends = [*(s.since for s in list(self._trail)[1:]), seen.since]
        fresh = situation.active_since  # what was open in private stays there, even once that's over
        before = [line(s, end) for s, end in zip(self._trail, ends, strict=False) if fresh is None or s.since >= fresh]
        talk = [f"{'You' if t.role == 'assistant' else 'Them'}: {t.content}" for t in situation.turns]
        parts = [
            _instructions("companion.md"),
            *extra,
            "<screen>",
            *(["Earlier:", *before] if before else []),
            "Now:",
            line(seen, now),
            "</screen>",
            *([] if picture or "<page>" in extra else [ONLY_THE_NAME]),
            *fenced("known", await self._knows(now) if self._knows is not None else []),
            *fenced("conversation", talk),
            *fenced("said", list(self._remarks)),
        ]
        live = LiveContext(
            now=now,
            timezone=situation.config.timezone,
            location=situation.config.location,
            known=situation.known,
            humor=situation.humor,
        )
        words = "\n".join(parts)
        request = build_request(situation.layers, ChannelKind.DESKTOP, live, history=[], user_message=words)
        if picture is None:
            return request
        source = {"type": "base64", "media_type": "image/jpeg", "data": picture}
        content = [{"type": "image", "source": source}, {"type": "text", "text": words}]
        return replace(request, messages=[{"role": "user", "content": content}])

    def _save(self, text: str, config: ConfigSnapshot, now: datetime) -> int | None:
        with transaction(self.factory) as session:
            latest = config_repo.get_config(session)
            if latest is None or not wants_remarks(latest):  # switched while she was thinking
                return None
            convo = conversation_repo.latest_active_conversation(session, now=now, idle=CONTINUITY_WINDOW)
            if convo is None:
                convo = conversation_repo.create_conversation(
                    session, channel=ChannelKind.DESKTOP.value, started_at=now
                )
            conversation_repo.append_message(
                session,
                convo.id,
                role="assistant",
                content=text,
                channel=ChannelKind.DESKTOP.value,
                created_at=now,
                model=config.fast_model or config.default_model,
            )
            return convo.id

    async def _speak(self, text: str, config: ConfigSnapshot, now: datetime, *, always: bool = False) -> bool:
        if quiet_hours(config, now) or self.company:
            return False
        if not always and not await self.one_more("spoken", SPOKEN_A_DAY, config, now):
            return False
        return await self._say(text)


def wants_remarks(config: ConfigSnapshot) -> bool:
    return (
        config.comments_unasked
        and not config.do_not_disturb
        and not config.privacy_mode
        and config.mode == mode_repo.ACTIVE
    )
