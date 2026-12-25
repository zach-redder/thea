"""Talking with someone who isn't Zach, or not surely (ADR 0021).

Nothing of Zach's is kept from them by asking the model nicely: it isn't there. This conversation has its own short
prompt, no tools, no profile, no records, memories, news or history of his, and it can't reach any of it. What's said
is held in memory for as long as they talk and never written down, so it can't get into his conversations either.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime
from importlib.resources import files
from typing import Protocol

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.llm.claude_client import Effort, LLMUnavailable, StreamEvent, TextDelta
from thea_agent.runtime.context_builder import ClaudeRequest, LiveContext, PromptLayers, Turn, build_request
from thea_db.db import transaction
from thea_db.repositories import config_repo, prompts_repo

logger = logging.getLogger(__name__)

PROMPT_NAME = "guest"
FORGET_AFTER_S = 5 * 60.0
KEPT_TURNS = 12
MAX_TOKENS = 200  # a few sentences
MAX_CHARS = 1000  # and no more is said, whatever they ask for: speech costs credits
DEADLINE_S = 30.0
TROUBLE = "I'm having trouble thinking right now. Give me a minute."
UNCLEAR = (
    "# This time you're not sure who it is\n\n"
    "Too little was said to tell whose voice this is, and it's quite likely your person. This replaces what's above "
    "about turning things down: if they ask you to do something, or for anything of your person's, don't say you "
    "can't, and don't mention your person. Once you recognize the voice, you can do it. So say only that you didn't "
    "catch who that was, and ask them to say it again in a full sentence. Anything else, just answer."
)


class LLM(Protocol):
    def stream_reply(
        self, request: ClaudeRequest, *, model: str, max_tokens: int, effort: Effort
    ) -> AsyncIterator[StreamEvent]: ...


@dataclass
class _Talk:
    turns: list[Turn] = field(default_factory=list)
    last: float = 0.0


def load_prompt(session: Session) -> str:
    row = prompts_repo.active_prompt(session, PROMPT_NAME)
    if row is not None:
        return row.prompt.strip()
    return files("thea_agent.runtime").joinpath("prompts", "guest.md").read_text(encoding="utf-8").strip()


def guest_request(
    prompt: str, history: list[Turn], said: str, *, now: datetime, timezone: str | None, unclear: bool
) -> ClaudeRequest:
    """All there is to know in this conversation."""
    return build_request(
        PromptLayers(core=prompt, profile_block="", situational=[UNCLEAR] if unclear else []),
        ChannelKind.VOICE,
        LiveContext(now=now, timezone=timezone),
        history=history,
        user_message=said,
    )


class Guests:
    def __init__(self, factory: sessionmaker[Session], llm: LLM, clock: Callable[[], datetime]) -> None:
        self._factory = factory
        self._llm = llm
        self._clock = clock
        self._talks: dict[str, _Talk] = {}
        self.forget_after_s = FORGET_AFTER_S

    async def reply(self, said: str, room: str, *, unclear: bool) -> AsyncIterator[str]:
        """The answer, as it's written. One at a time: the caller holds the room."""

        def read() -> tuple[str, str | None, str | None]:
            with transaction(self._factory) as session:
                config = config_repo.get_config(session)
                if config is None:
                    return load_prompt(session), None, None
                # A stranger is where a slip costs most, so not the fast model.
                model = config.default_model or config.fast_model
                return load_prompt(session), model, config.timezone

        prompt, model, timezone = await asyncio.to_thread(read)
        if model is None:
            yield TROUBLE
            return
        talk = self._talks.get(room)
        if talk is None or time.monotonic() - talk.last >= self.forget_after_s:
            talk = self._talks[room] = _Talk()
        request = guest_request(prompt, talk.turns, said, now=self._clock(), timezone=timezone, unclear=unclear)
        text = ""
        try:
            async with asyncio.timeout(DEADLINE_S):
                async for event in self._llm.stream_reply(request, model=model, max_tokens=MAX_TOKENS, effort="low"):
                    if isinstance(event, TextDelta) and len(text) < MAX_CHARS:
                        text += event.text
                        yield event.text
        except (LLMUnavailable, TimeoutError) as err:
            logger.warning("couldn't answer a guest (%s)", type(err).__name__)
        if not text.strip():
            yield TROUBLE
            return
        talk.turns = [*talk.turns, Turn("user", said), Turn("assistant", text.strip())][-KEPT_TURNS:]
        talk.last = time.monotonic()
