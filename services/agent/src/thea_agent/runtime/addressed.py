"""Was that meant for her? The last look at what Zach says without her name (docs/ambient-and-home.md, ADR 0028).

The voice service settles the clear cases by itself. What only might be for her gets one quick look from the fast
model, with the last of their conversation. If it's a no, nothing of it is kept or logged. Being told "I wasn't
talking to you", or having to be called for something she let pass, moves the bar; only the count of that is kept.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime.context_builder import ClaudeRequest, clean_awareness_text
from thea_agent.runtime.loop import CONTINUITY_WINDOW
from thea_agent.runtime.reception import Reception
from thea_db.db import transaction
from thea_db.repositories import config_repo, conversation_repo, mode_repo
from thea_db.repositories.config_repo import ConfigSnapshot
from thea_db.repositories.conversation_repo import MessageRow
from thea_db.session_store import SessionStore

logger = logging.getLogger(__name__)

JUDGED_A_DAY = 400  # a hundredth of a cent each
BAR, STEP, LOWEST, HIGHEST = 0.5, 0.05, 0.3, 0.9
TURNS_SHOWN = 6
MAX_TOKENS = 100
DEADLINE_S = 4.0  # an answer that comes later than this is stranger than none
SAID_AGAIN_IN = timedelta(seconds=30)
TAKEN_BACK_IN = timedelta(minutes=2)
SORRY = "My mistake."

_NOT_HER = re.compile(
    r"^\W*(?:(?:no|sorry|thea|oh|hey)\W+)*(?:(?:i (?:wasn'?t|was not)|i'?m not|i am not) (?:talking|speaking) to you"
    r"|not you|(?:that|this|it) (?:wasn'?t|was not|isn'?t|is not) (?:meant )?for you)(?:\W+thea)?\W*$",
    re.IGNORECASE,
)


class Meant(BaseModel):
    for_her: float = Field(description="How likely it is that this was said to her, from 0 to 1")


def not_for_her(text: str) -> bool:
    return bool(_NOT_HER.match(text.replace("\u2019", "'")))


@cache
def _instructions() -> str:
    return (Path(__file__).parent / "prompts" / "addressed.md").read_text(encoding="utf-8").strip()


def _words(text: str) -> set[str]:
    return set(re.findall(r"[\w']+", text.casefold()))


def _request(
    said: str, before: Sequence[MessageRow], now: datetime, *, company: bool, sure_voice: bool
) -> ClaudeRequest:
    talk = [f"{'THEA' if m.role == 'assistant' else 'Owner'}: {clean_awareness_text(m.content)}" for m in before]
    ago = f"{max(0, round((now - before[-1].created_at).total_seconds() / 60))} minutes ago" if before else ""
    parts = [
        *([f"The last they said to each other, {ago}:", "<talk>", *talk, "</talk>"] if talk else []),
        *([] if talk else ["They haven't talked in the last couple of hours."]),
        *(["Someone else was talking in the room within the last half minute, or a video was."] if company else []),
        *([] if sure_voice else ["It was too little to be sure it's the owner's voice."]),
        "",
        "Said just now:",
        f"<said>{clean_awareness_text(said, 500)}</said>",
    ]
    return ClaudeRequest(
        system=[{"type": "text", "text": _instructions()}],
        messages=[{"role": "user", "content": "\n".join(parts)}],
    )


@dataclass(frozen=True)
class _Answered:
    session_id: int
    since: datetime


class Judge:
    def __init__(
        self,
        factory: sessionmaker[Session],
        redis: Redis,
        llm: StructuredLLM,
        reception: Reception,
        store: SessionStore,
    ) -> None:
        self._factory = factory
        self._redis = redis
        self._llm = llm
        self._reception = reception
        self._store = store
        self._let_pass: tuple[set[str], datetime] | None = None  # for half a minute, and only here
        self._answered: _Answered | None = None

    async def meant(self, said: str, now: datetime, *, company: bool = False, sure_voice: bool = True) -> bool:
        config, before = await asyncio.to_thread(self._read, now)
        model = (config.fast_model or config.default_model) if config else None
        if config is None or model is None or config.privacy_mode or config.mode != mode_repo.ACTIVE:
            return False
        if not await self._one_more(now.astimezone(ZoneInfo(config.timezone or "UTC"))):
            return False
        try:
            async with asyncio.timeout(DEADLINE_S):
                answer = await self._llm.structured(
                    _request(said, before, now, company=company, sure_voice=sure_voice),
                    model=model,
                    max_tokens=MAX_TOKENS,
                    output_format=Meant,
                )
        except (LLMUnavailable, TimeoutError) as err:
            logger.warning("couldn't tell if that was for her (%s)", type(err).__name__)
            return False
        yes = answer.for_her >= await self.bar(now)
        self._let_pass = None if yes else (_words(said), now)
        if not yes:
            logger.info("let pass: probably not for her (%.2f)", answer.for_her)
        return yes

    async def bar(self, now: datetime) -> float:
        learned = await self._reception.learned(now)
        return min(HIGHEST, max(LOWEST, round(BAR + STEP * (learned.wrong - learned.missed), 2)))

    async def called(self, said: str, now: datetime) -> None:
        """He used her name. If it's what she has just let pass, she should have known."""
        if self._let_pass is None:
            return
        (words, at), again = self._let_pass, _words(said)
        if now - at > SAID_AGAIN_IN:
            self._let_pass = None
        elif len(words & again) >= max(1, len(words | again)) / 2:
            self._let_pass = None
            await self._reception.count("hearing:missed", now)

    def answered(self, session_id: int, since: datetime) -> None:
        """She took something to be for her, and answered it."""
        self._answered = _Answered(session_id, since)

    async def take_back(self, now: datetime) -> bool:
        """It wasn't: the exchange goes, and she's more careful. False if there's nothing to take back."""
        last, self._answered = self._answered, None
        if last is None or now - last.since > TAKEN_BACK_IN:
            return False

        def remove() -> None:
            with transaction(self._factory) as session:
                conversation_repo.remove_since(session, last.session_id, last.since)

        await asyncio.to_thread(remove)
        await self._store.drop_turns(last.session_id)
        await self._reception.count("hearing:wrong", now)
        return True

    def _read(self, now: datetime) -> tuple[ConfigSnapshot | None, list[MessageRow]]:
        with transaction(self._factory) as session:
            config = config_repo.get_config(session)
            convo = conversation_repo.latest_active_conversation(session, now=now, idle=CONTINUITY_WINDOW)
            return config, (
                list(conversation_repo.list_messages(session, convo.id, limit=TURNS_SHOWN)) if convo else []
            )

    async def _one_more(self, local: datetime) -> bool:
        key = f"addressed:judged:{local.date()}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, 2 * 24 * 3600)
            count, _ = await pipe.execute()
        return int(count) <= JUDGED_A_DAY
