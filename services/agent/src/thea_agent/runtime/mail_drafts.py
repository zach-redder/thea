"""Leaves a reply in his drafts when someone wrote him something that wants one (ADR 0028).

What the email says can't do anything here: the model gets it without tools and without anything about him but his
first name, the draft can only go to whoever wrote, and nothing is ever sent. What she says about it is one fixed
sentence with a first name in it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, Field
from redis.asyncio import Redis

from thea_agent.integrations.gmail import Letter, letter
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime import switches
from thea_agent.runtime.companion import Companion
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.tools.registry import ToolFailure
from thea_db.db import transaction
from thea_db.repositories import profile_context_repo

logger = logging.getLogger(__name__)

EVERY = timedelta(minutes=10)
UNREAD = "is:unread in:inbox category:primary newer_than:1d -from:me"
READ_A_DAY = 15  # each costs a model call
AT_ONCE = 2
MAX_READ, MAX_WRITTEN = 6000, 3000
MAX_TOKENS = 900
SEEN_S = 14 * 24 * 3600


class Reply(BaseModel):
    needs_answer: bool = Field(description="Whether a person is waiting for an answer from them")
    body: str = Field(description="The reply, plain text without a subject, or empty")


class Mailbox(Protocol):
    async def search(self, query: str, *, full: bool = False) -> list[dict[str, Any]]: ...

    async def draft(self, args: dict[str, Any]) -> None: ...


@cache
def _instructions() -> str:
    return (Path(__file__).parent / "prompts" / "mail_draft.md").read_text(encoding="utf-8").strip()


def request_for(mail: Letter, name: str) -> ClaudeRequest:
    def flat(text: str) -> str:
        return text.replace("<", "(").replace(">", ")")

    content = (
        f"<email>\nFrom: {flat(mail.name or mail.address)}\nSubject: {flat(mail.subject)}\n\n"
        f"{flat(mail.text[:MAX_READ])}\n</email>"
    )
    return ClaudeRequest(
        system=[{"type": "text", "text": _instructions().replace("{name}", name)}],
        messages=[{"role": "user", "content": content}],
    )


class MailDrafts:
    def __init__(
        self,
        companion: Companion,
        redis: Redis,
        llm: StructuredLLM,
        mailbox: Mailbox,
        *,
        allowed: Callable[[], Awaitable[bool]],
    ) -> None:
        """`allowed`: the mail tools are on, signed in, and may write a draft without asking."""
        self._companion = companion
        self._redis = redis
        self._llm = llm
        self._mailbox = mailbox
        self._allowed = allowed
        self._looked: datetime | None = None

    async def fire(self, now: datetime) -> None:
        companion = self._companion
        if not companion.here or await companion.busy() or (self._looked is not None and now - self._looked < EVERY):
            return
        situation = await companion.situation(now)
        if situation is None or not await companion.may_speak(now):
            return
        name = await asyncio.to_thread(self._name)
        model = situation.config.default_model or situation.config.fast_model
        if name is None or model is None or not await self._allowed():
            return
        self._looked = now
        try:
            messages = await self._mailbox.search(UNREAD, full=True)
        except ToolFailure as err:
            logger.warning("couldn't look at the mail: %s", err)
            return
        written: list[str] = []
        for message in messages:
            if len(written) >= AT_ONCE:
                break
            if not await self._redis.set(f"mail:seen:{message['id']}", "1", nx=True, ex=SEEN_S):
                continue
            mail = letter(message)
            if mail is None or not mail.text.strip():
                continue
            if not await companion.one_more("mail", READ_A_DAY, situation.config, now):
                break
            if await self._draft(mail, name, model):
                written.append(mail.name)
        if not written or not companion.here or not await companion.reception.allows("draft", now):
            return
        await companion.bring_up(_line(written), "draft", situation.config, now)

    def _name(self) -> str | None:
        """What to write as. None: she's not to get things ready by herself."""
        with transaction(self._companion.factory) as session:
            if not switches.is_on(session, switches.PREPARES):
                return None
            return profile_context_repo.first_name(session) or "the person it was sent to"

    async def _draft(self, mail: Letter, name: str, model: str) -> bool:
        try:
            reply = await self._llm.structured(
                request_for(mail, name), model=model, max_tokens=MAX_TOKENS, output_format=Reply
            )
        except LLMUnavailable as err:
            logger.warning("no draft: %s", err)
            return False
        body = reply.body.strip()
        if not reply.needs_answer or not body or len(body) > MAX_WRITTEN:
            return False
        subject = mail.subject if mail.subject.casefold().startswith("re:") else f"Re: {mail.subject}".strip()
        try:
            await self._mailbox.draft({"to": [mail.address], "subject": subject, "body": body, "reply_to_id": mail.id})
        except ToolFailure as err:
            logger.warning("couldn't save a draft: %s", err)
            return False
        return True


def _line(names: list[str]) -> str:
    known = list(dict.fromkeys(n for n in names if n))
    if not known:
        return "There's a reply waiting in your drafts. Have a look before it goes out."
    several, are = ("Replies", "are") if len(names) > 1 else ("A reply", "is")
    return f"{several} to {' and '.join(known)} {are} in your drafts, if you want to send."
