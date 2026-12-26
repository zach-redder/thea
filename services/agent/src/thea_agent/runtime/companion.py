"""What she says unasked about what Zach is doing on the PC (docs/agent-runtime.md#proactivity).

The desktop app says which window he's in. Once he has stayed with it for a bit, the fast model gets one look and
may say one thing, or nothing, which is the usual answer. Everything here is about not being a nuisance: never
over a conversation, a recording, do-not-disturb or a mode that isn't active, with a gap between remarks and a
limit a day. Window titles are other people's words as often as his, so the model gets them as data, has no
tools, and they are neither stored nor logged.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.channels.live import LiveFeed, LiveRemark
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

DWELL_S = 20.0  # passing through a window isn't doing something
RETRY_S = 60.0
BETWEEN_ASKING = timedelta(minutes=4)  # each look costs a model call
BETWEEN_REMARKS = timedelta(minutes=10)
AFTER_TALKING = timedelta(minutes=1)
A_BREAK = timedelta(minutes=10)
AGAIN_AFTER = timedelta(hours=1)  # an hour at the same thing is news again
ASKED_A_DAY = 30
SPOKEN_A_DAY = 4  # said out loud; the voice has a monthly allowance. The rest shows on the screen
TRAIL = 12
TURNS_SHOWN = 6
MAX_TOKENS = 200
_DAY_S = 2 * 24 * 3600


class Remark(BaseModel):
    worth_saying: bool = Field(description="False unless a good friend in the room would really say it")
    text: str = Field(description="The remark, one short sentence, or empty")


MAX_REMARK_CHARS = 240


@dataclass(frozen=True)
class Seen:
    app: str
    title: str
    since: datetime


@dataclass(frozen=True)
class Back:
    at: datetime
    gone: timedelta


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
def _instructions() -> str:
    return (Path(__file__).parent / "prompts" / "companion.md").read_text(encoding="utf-8").strip()


def quiet_hours(config: ConfigSnapshot, now: datetime) -> bool:
    begin, end = config.do_not_disturb_start, config.do_not_disturb_end
    if begin is None or end is None or begin == end:
        return False
    local = now.astimezone(ZoneInfo(config.timezone or "UTC")).time()
    return begin <= local < end if begin < end else local >= begin or local < end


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
    ) -> None:
        self.factory = factory
        self.store = store
        self._redis = redis
        self._llm = llm
        self._live = live
        self._say = say
        self._note = note
        self._busy = busy
        self.reception = reception
        self._hushed = hushed
        self._clock = clock
        self.dwell_s, self.retry_s = DWELL_S, RETRY_S
        self._trail: deque[Seen] = deque(maxlen=TRAIL)
        self._considered: dict[tuple[str, str], datetime] = {}
        self._now: Seen | None = None
        self._last_said: datetime | None = None
        self._last_asked: datetime | None = None
        self._waiting: asyncio.Task[None] | None = None
        # For moments.py: since when he's been at it without a break, and the last time he came back.
        self.at_it_since: datetime | None = None
        self.back: Back | None = None
        self._left: datetime | None = None

    @property
    def here(self) -> bool:
        return self._now is not None

    async def busy(self) -> bool:
        return await self._busy()

    def saw(self, app: str, title: str) -> None:
        """What's in front from now on. Empty: he's away, or it's private."""
        if self._now is not None:
            self._trail.append(self._now)
        now, was_here = self._clock(), self.here
        self._now = Seen(app, title, now) if app or title else None
        if self.here and not was_here:
            gone = now - self._left if self._left is not None else None
            if gone is None or gone >= A_BREAK:
                self.at_it_since = now
                self.back = Back(now, gone) if gone is not None else None
        elif was_here and not self.here:
            self._left = now

    def noticed(self, app: str, title: str) -> None:
        self.saw(app, title)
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
        if before is not None and now - before < AGAIN_AFTER:
            return False
        situation = await self.situation(now)
        if situation is None or not await self._may_ask(situation.config, now):
            return False
        self._considered = {k: at for k, at in self._considered.items() if now - at < AGAIN_AFTER}
        self._considered[(seen.app, seen.title)] = now
        if not await self.reception.allows("screen", now):
            return False
        text = await self._think(situation, seen, now)
        # Things move on while she thinks.
        if not text or self._now is not seen or await self._busy():
            return False
        return await self.bring_up(text, "screen", situation.config, now)

    async def bring_up(
        self,
        text: str,
        kind: str,
        config: ConfigSnapshot,
        now: datetime,
        *,
        outside: bool = False,
        offer: str | None = None,
    ) -> bool:
        """Out loud if that's all right now, else as a note on the desktop. False: not any more.

        `kind` is what she learns by: whether he answers remarks like it.
        `offer`: the protocol she's asking about. A few words, and useless in silence, so they're always spoken."""
        if not await self.keep(text, config, now, outside=outside, offer=offer):
            return False
        if not await self._speak(text, config, now, always=offer is not None):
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
        await self._redis.set("companion:said", "1", px=int(BETWEEN_REMARKS.total_seconds() * 1000))
        self._last_said = now
        # Without a cached history the next turn reads all of it from the database, this included.
        if await self.store.get_turns(session_id) is not None:
            await self.store.append_turn(session_id, StoredTurn("assistant", text))
        await self.store.set_current(session_id, channel=ChannelKind.DESKTOP.value)
        await self.store.add_remark(session_id, text, outside=outside)
        self._live.publish(LiveRemark(session_id=session_id, text=text, offer=offer))
        return True

    async def situation(self, now: datetime) -> Situation | None:
        """None: not now."""
        if await self.reception.quiet() or (self._hushed is not None and await self._hushed()):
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

    async def may_speak(self, now: datetime) -> bool:
        """Whether her last remark is long enough ago."""
        if self._last_said is not None:
            return now - self._last_said >= BETWEEN_REMARKS
        return not await self._redis.exists("companion:said")  # said just before a restart

    async def _may_ask(self, config: ConfigSnapshot, now: datetime) -> bool:
        if self._last_asked is not None and now - self._last_asked < BETWEEN_ASKING:
            return False
        if not await self.may_speak(now):
            return False
        if not await self.one_more("asked", ASKED_A_DAY, config, now):
            return False
        self._last_asked = now
        return True

    async def one_more(self, what: str, most: int, config: ConfigSnapshot, now: datetime) -> bool:
        """Counts one more today, unless that's too many."""
        day = now.astimezone(ZoneInfo(config.timezone or "UTC")).date()
        key = f"companion:{what}:{day}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, _DAY_S)
            count, _ = await pipe.execute()
        return int(count) <= most

    async def _think(self, situation: Situation, seen: Seen, now: datetime) -> str:
        config = situation.config
        model = config.fast_model or config.default_model
        if model is None:
            return ""
        try:
            remark = await self._llm.structured(
                self._request(situation, seen, now), model=model, max_tokens=MAX_TOKENS, output_format=Remark
            )
        except LLMUnavailable as err:
            logger.warning("no remark: %s", err)
            return ""
        text = " ".join(remark.text.split())
        if not remark.worth_saying or len(text) > MAX_REMARK_CHARS or find_banned(text):
            return ""
        return text

    def _request(self, situation: Situation, seen: Seen, now: datetime) -> ClaudeRequest:
        def line(what: Seen, until: datetime) -> str:
            minutes = round((until - what.since).total_seconds() / 60)
            name = clean_awareness_text(f"{what.app.removesuffix('.exe')}: {what.title}")
            return f"- {name} ({minutes} min)" if minutes else f"- {name}"

        ends = [*(s.since for s in list(self._trail)[1:]), seen.since]
        fresh = situation.active_since  # what was open in private stays there, even once that's over
        before = [line(s, end) for s, end in zip(self._trail, ends, strict=False) if fresh is None or s.since >= fresh]
        talk = [
            f"- {'You' if t.role == 'assistant' else 'Them'}: {clean_awareness_text(t.content)}"
            for t in situation.turns
        ]
        parts = [
            _instructions(),
            "<screen>",
            *(["Earlier:", *before] if before else []),
            "Now:",
            line(seen, now),
            "</screen>",
        ]
        if talk:
            parts += ["", "The last of your conversation:", "<conversation>", *talk, "</conversation>"]
        live = LiveContext(
            now=now,
            timezone=situation.config.timezone,
            location=situation.config.location,
            known=situation.known,
            humor=situation.humor,
        )
        return build_request(situation.layers, ChannelKind.DESKTOP, live, history=[], user_message="\n".join(parts))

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
        if quiet_hours(config, now):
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
