"""One conversational turn: resolve the session -> build context -> stream the model (+ tools) -> persist.

Recalled memories ride below the cache breakpoint. Tools (ADR 0013) run in rounds inside the turn;
only the final text is kept as the assistant message. Invariants:
- the cached system prefix is byte-stable for a conversation (context_builder),
- user/assistant roles strictly alternate (a failed turn's user message merges into the next),
- Postgres is the record; Redis only caches recent turns and is rebuilt on a miss,
- side effects never block the reply stream (persistence happens after the last delta),
- the tool list is fixed for a conversation (it sits in the cache prefix), chosen on its first turn.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import re
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.llm.claude_client import Done, Effort, LLMUnavailable, StreamEvent, TextDelta, ToolUse, Usage
from thea_agent.memory.retrieval import Recalled
from thea_agent.runtime import context_builder, humor
from thea_agent.runtime.context_builder import Away, ClaudeRequest, LiveContext, MemoryNote, PromptLayers, Turn
from thea_agent.runtime.delivery import Tone, Tones, untoned
from thea_agent.runtime.humor import Humor
from thea_agent.runtime.intent_router import asks_for_action, route
from thea_agent.runtime.jobs import Job, Report, so_far
from thea_agent.runtime.modes import OFF_REPLY, REPLIES, wanted
from thea_agent.runtime.persona_guard import find_banned
from thea_agent.runtime.phone import phone_lines
from thea_agent.runtime.prompt_loader import load_layers
from thea_agent.runtime.protocols import MARK
from thea_agent.runtime.protocols import Protocol as ActiveProtocol
from thea_agent.runtime.reflexes import TOOL as REFLEX_TOOL
from thea_agent.runtime.reflexes import Reflex
from thea_agent.stats.records import GROUP as RECORDS
from thea_agent.tools.executor import ApprovalRequested, ToolExecutor, ToolFinished, ToolOutcome, ToolStarted
from thea_agent.tools.registry import ToolContext
from thea_db.awareness_store import Awareness, AwarenessStore
from thea_db.db import transaction
from thea_db.phone_store import PhoneStore
from thea_db.repositories import (
    config_repo,
    conversation_repo,
    memory_repo,
    mode_repo,
    phrase_repo,
    record_repo,
    tool_repo,
)
from thea_db.repositories.config_repo import ConfigSnapshot
from thea_db.repositories.record_repo import Known
from thea_db.repositories.tool_repo import ToolGroup
from thea_db.session_store import SessionStore
from thea_db.session_store import Turn as StoredTurn

logger = logging.getLogger(__name__)

# How long after the last message a new message (from any device) still continues the same
# conversation. docs/memory.md calls this the continuity window; tune here, not per client.
CONTINUITY_WINDOW = timedelta(hours=2)
# What a reply may take, thinking aside. Voice replies are spoken, so they're capped much lower.
MAX_TOKENS = {ChannelKind.VOICE: 400, ChannelKind.PHONE: 800, ChannelKind.WEB: 1500, ChannelKind.DESKTOP: 1500}
# Wall-clock deadline for the model call, on top of the SDK's own timeout/retries.
TURN_DEADLINE_S = 90.0
# A previous reply this long was a considered answer: keep its follow-ups on the default model.
DEEP_REPLY_WORDS = 60
# Tool rounds per turn before she stops and says so; a runaway loop costs money on every round.
MAX_TOOL_ROUNDS = 12
PC_TOOL_ROUNDS = 30  # looking and clicking takes many small steps
JOB_ROUNDS = 80
PC_REPLY_TOKENS = 4000  # room to write a file
TOOL_TURN_TOKENS = 1000  # a tool's arguments have to fit too, however short the reply
# Work on the PC that takes judgment: from here on the better model does it.
PC_WORK = frozenset(f"desktop_{name}" for name in ("screenshot", "input", "command", "files", "windows"))
KEEPS_WHAT_WAS_SAID = frozenset(
    {"memory_manage", "personal_records", "transcripts", "reminders", "habits", "tasks", "focus"}
)
# How she should be is between her and Zach, and a helper started in private may finish after it.
NOT_FOR_HELPERS = frozenset(
    {
        *("job_start", "job_status", "job_stop", "job_continue"),
        *("mode_switch", "preference_save", "preference_forget"),
        *("protocol_run", "protocol_save", "protocol_remove"),
    }
)
# He means what's in front of him, so she looks before answering instead of saying that she will.
_ABOUT_THE_SCREEN = re.compile(
    r"\b(?:(?:my|the|this|on) (?:screen|monitor)|look at (?:this|that|it)|(?:do|can) you see"
    r"|what am i (?:looking at|doing)"
    r"|(?:this|that) (?:page|window|tab|error|code|button|website|video|image|picture|chart|message|popup))\b",
    re.IGNORECASE,
)
# The thing under the pointer. "What's this?" by itself only counts out loud: written, it's often about the talk.
_POINTING = re.compile(
    r"\b(?:(?:i['’]?m|i am) pointing|under (?:my|the) (?:mouse|cursor|pointer|finger|hand))\b", re.IGNORECASE
)
_WHATS_THIS = re.compile(
    r"^\W*(?:(?:hey|thea|okay|ok|so|and|please|can you|could you)\W+)*"
    r"(?:what(?:['’]s| is| are| does| do) (?:this|that|these|those)"
    r"(?: here| thing| there| do| for| mean| say)*|(?:explain|fix|translate|read) (?:this|that)(?: here| for me)*)"
    r"(?:\W+(?:please|thea))*\W*$",
    re.IGNORECASE,
)
# "On it", "Opened it": fine to say, as long as a tool was called too.
_CLAIMS = re.compile(
    r"\b(?:on it|done|all set|there you go|here (?:it|you) (?:is|go)|got it|sure|okay|right away"
    r"|one (?:sec|moment|second)|i'?(?:ll|m going to|m on|ve)|let me"
    r"|(?:open|start|add|creat|play|search|click|look|find|check|sav|mak|pull|set|turn"
    r"|clos|mov|send|writ|typ|updat|delet|remov|remind|work|gett)(?:ing|ting|ning)"
    r"|(?:opened|started|added|created|playing|clicked|saved|made|pulled|closed|moved|sent|wrote|typed|updated|deleted"
    r"|removed|scheduled|logged|marked|changed|switched|fixed|renamed))\b",
    re.IGNORECASE,
)
_ABOUT_TO = re.compile(
    r"\b(?:let me|i'?ll|i'?m going to|i am going to|next i|now i)\b(?! know)[^.?!]*[.!:\u2026]*\s*$", re.IGNORECASE
)
_NOTHING_LEFT = re.compile(r"^\W*ok(?:ay)?\W*$", re.IGNORECASE)
_PASS = re.compile(r"^PASS\W*$")
UNCALLED = (
    "<note>\nThey said this out loud in the room without your name. If it's clearly not meant for you (talking to "
    "someone else, on a call, to themselves, reading aloud), answer only: PASS. If it could be for you, just answer.\n"
    "</note>"
)
CHECK_IDLE = (
    "<check>\nThis is an automatic check, not them. You called no tool, so nothing has happened yet. If they asked "
    "you to do something, do it now with your tools. If it can't be done, say that in one sentence. If there was "
    "nothing to do, or you were asking them something, answer only: OK\n</check>"
)
CHECK_ACTED = (
    "<check>\nThis is an automatic check, not them. You said what you'd do next and then stopped. Do it now with your "
    "tools and finish the job, then say how it went. If it's all done already, answer only: OK\n</check>"
)
HELPER = (
    "You're working on this by yourself in the background; they're busy with something else and can't answer you.\n"
    "<job>\n{task}\n</job>\n"
    "{so_far}First give your plan with job_progress, three to seven steps in a few words each. Then do all of it with "
    "your tools, and say with job_progress each time a step is done and what you found that matters. When something "
    "fails, try another way. Check the result before you call it done. "
    "Then write the one message they'll get from you: what came of it, in one to four sentences, said as you'd say it "
    "to them. Say plainly what you couldn't do. If there's a lot to read, put it in a file and say where it is."
)
CACHE_LIFE_S = 5 * 60  # how long the provider keeps an unused prompt prefix
# Which thea.tools group gates each awareness source; a source not listed here is never shown.
AWARENESS_GROUPS = {
    "github": "github_manage",
    "calendar": "calendar_manage",
    "vercel": "vercel_status",
    "render": "render_status",
    "supabase": "supabase_status",
}


async def _nothing() -> None:
    return None


def news_lines(items: Sequence[Awareness], groups: Mapping[str, ToolGroup]) -> tuple[str, ...]:
    """Lines from syncs whose switch is on right now, so turning one off takes effect immediately."""
    return tuple(
        line
        for item in items
        if (g := groups.get(AWARENESS_GROUPS.get(item.source, ""))) is not None and g.enabled
        for line in item.lines
    )


AWAY_S = 2.5  # an answer waits no longer for what was missed
FALLBACK_REPLY = "I'm having trouble thinking right now. Give me a minute and try again."
STOPPED_REPLY = "Okay, stopped."
GAVE_UP_REPLY = "I couldn't get that finished; it was taking too many steps."
REFLEX_FAILED = "The house didn't take that. Try it again in a moment."
REFUSAL_REPLY = "I'm not going to help with that one."


class AwayLike(Protocol):
    def is_here(self) -> bool: ...
    async def heard(self, now: datetime) -> None: ...
    async def news(self, now: datetime) -> Away | None: ...
    async def told(self) -> None: ...


class Recaller(Protocol):
    async def recall(self, text: str, *, now: datetime) -> list[Recalled]: ...


class ProtocolsLike(Protocol):
    async def wanted(self, text: str) -> Callable[[ToolContext], Awaitable[str]] | None: ...

    async def active(self) -> ActiveProtocol | None: ...


class ReflexLike(Protocol):
    async def consider(self, text: str, room: str | None) -> Reflex | None: ...


class LLM(Protocol):
    def stream_reply(
        self, request: ClaudeRequest, *, model: str, max_tokens: int, effort: Effort
    ) -> AsyncIterator[StreamEvent]: ...


@dataclass(frozen=True)
class TurnStarted:
    session_id: int


@dataclass(frozen=True)
class TurnDone:
    session_id: int
    reply: str
    created_at: datetime
    model: str
    flagged: list[str]


@dataclass(frozen=True)
class TurnFailed:
    session_id: int
    reply: str
    reason: str


TurnEvent = TurnStarted | TextDelta | Tone | TurnDone | TurnFailed | ToolStarted | ApprovalRequested | ToolFinished


@dataclass
class _Prepared:
    session_id: int
    config: ConfigSnapshot | None
    layers: PromptLayers
    asked: str  # what was said, or what it stands for if it was one of the phrases
    groups: dict[str, ToolGroup] = field(default_factory=dict)
    switched_to: str | None = None
    message_id: int = 0
    settled: Reflex | None = None  # the answer needs no thinking: a switched mode, or she's off
    known: Known = Known((), ())
    private: bool = False
    may_pass: bool = False  # it may turn out not to have been for her, and then nothing of it is kept
    humor: Humor = Humor()
    before: list[StoredTurn] | None = None  # the conversation without this turn, once it's read


@dataclass
class _Work:
    messages: list[dict[str, Any]]
    model: str
    rounds: int
    better: str | None  # the model for what takes judgment
    effort: Effort = "low"  # talking should feel instant; work on the PC is worth a thought
    texts: list[str] = field(default_factory=list)
    usage: Usage = Usage(0, 0, 0, 0)
    latency_ms: int = 0
    done: Done | None = None
    ending: str | None = None  # it was cut short, and this says so
    failed: str | None = None
    may_pass: bool = False  # nobody said her name, so it may not be for her
    passed: bool = False
    hide: Callable[[], Awaitable[None]] | None = None  # takes this turn into a private conversation, once


def _add_usage(a: Usage, b: Usage) -> Usage:
    return Usage(
        a.input_tokens + b.input_tokens,
        a.output_tokens + b.output_tokens,
        a.cache_read_tokens + b.cache_read_tokens,
        a.cache_write_tokens + b.cache_write_tokens,
    )


def _utc_now() -> datetime:
    return datetime.now(UTC)


class EyesLike(Protocol):
    @property
    def company(self) -> bool: ...
    async def seen(self, now: datetime) -> tuple[str, ...]: ...
    def reflex(self, text: str) -> Reflex | None: ...


class TurnRunner:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        store: SessionStore,
        llm: LLM,
        clock: Callable[[], datetime] = _utc_now,
        retriever: Recaller | None = None,
        tools: ToolExecutor | None = None,
        awareness: AwarenessStore | None = None,
        phone: PhoneStore | None = None,
        reflexes: ReflexLike | None = None,
        protocols: ProtocolsLike | None = None,
        on_mode: Callable[[str, str], Awaitable[None]] | None = None,
        on_heard: Callable[[str, datetime], Awaitable[None]] | None = None,
        away: AwayLike | None = None,
    ) -> None:
        """`on_heard` gets what Zach surely said to her, once that's clear."""
        self._on_mode = on_mode
        self.away = away
        self.eyes: EyesLike | None = None
        self._on_heard = on_heard
        self._reflexes = reflexes
        self._protocols = protocols
        self._phone = phone
        self._awareness = awareness
        self._retriever = retriever
        self._tools = tools
        self._factory = session_factory
        self._store = store
        self._llm = llm
        self._clock = clock
        self._running = 0

    async def run(
        self,
        text: str,
        *,
        channel: ChannelKind,
        session_id: int | None = None,
        room: str | None = None,
        unsure: bool = False,
        uncalled: bool = False,
    ) -> AsyncIterator[TurnEvent]:
        """`uncalled`: nobody said her name. If she finds it wasn't for her, the turn ends without a reply and
        nothing of it is kept.
        `unsure`: these words may not be Zach's (heard over her own voice), so be as careful as after
        reading outside text."""
        self._running += 1
        try:
            turn = self._turn(text, channel, session_id, room, unsure, uncalled)
            tones = Tones()
            async with aclosing(turn):
                async for event in turn:
                    if isinstance(event, TextDelta):
                        for piece in tones.feed(event.text):
                            yield piece
                        continue
                    for piece in tones.rest():
                        yield piece
                    yield event
        finally:
            self._running -= 1

    async def switched(self, mode: str, by: str) -> None:
        """After every switch, however it was asked for."""
        if self._on_mode is not None:
            await self._on_mode(mode, by)

    @property
    def running(self) -> bool:
        """Whether someone is being answered right now."""
        return self._running > 0

    async def _turn(
        self,
        text: str,
        channel: ChannelKind,
        session_id: int | None,
        room: str | None,
        unsure: bool,
        uncalled: bool,
    ) -> AsyncGenerator[TurnEvent]:
        now = self._clock()
        preparing = asyncio.create_task(asyncio.to_thread(self._prepare, text, channel, session_id, room, now, unsure))
        try:
            prepared = await asyncio.shield(preparing)
        except asyncio.CancelledError:
            if uncalled:  # the words are being saved, whether or not anyone still waits for it
                await self._forget(await preparing)
            raise
        prepared.may_pass = uncalled
        turn = self._reply(prepared, text, channel, room, unsure, now)
        try:
            async with aclosing(turn):
                async for event in turn:
                    yield event
        finally:  # however it ended: this can't be left to the way out that goes well
            if prepared.may_pass:
                await asyncio.shield(self._forget(prepared))
            elif self._on_heard is not None and not unsure:
                try:
                    await asyncio.shield(self._on_heard(text, now))
                except Exception as err:  # what she learns from it is never worth a reply
                    logger.warning("couldn't take note of an answer (%s)", type(err).__name__)

    async def _reply(
        self,
        prepared: _Prepared,
        text: str,
        channel: ChannelKind,
        room: str | None,
        unsure: bool,
        now: datetime,
    ) -> AsyncGenerator[TurnEvent]:
        sid, uncalled = prepared.session_id, prepared.may_pass
        yield TurnStarted(sid)

        asked = prepared.asked
        if prepared.switched_to is not None:
            await self.switched(prepared.switched_to, channel.value)
        # Texting from elsewhere isn't coming back; talking to her here is.
        back = self.away is not None and not unsure and (channel is ChannelKind.VOICE or self.away.is_here())
        if back and self.away is not None and not uncalled:
            await self.away.heard(now)
        reflex = prepared.settled
        awake = prepared.config is None or prepared.config.mode == mode_repo.ACTIVE
        if not unsure and (reflex is None or (awake and prepared.switched_to is None)):
            # "Back to normal" is about her mode too; when that's normal already, it means the protocol.
            reflex = await self._protocol(asked) or reflex
        if reflex is None and self.eyes is not None and not unsure:
            reflex = self.eyes.reflex(asked)
        if reflex is None and not unsure:
            reflex = await self._reflex(asked, room, prepared.groups)
        if reflex is not None:
            prepared.may_pass = False
            async for reflex_event in self._act_on(reflex, text, channel, prepared, now):
                yield reflex_event
            return

        history, recalled, away = await asyncio.gather(
            self._history(sid),
            self._recall(asked, now),
            self._while_away(prepared.config, now) if back else _nothing(),
        )
        before = prepared.before = [StoredTurn(t.role, t.content) for t in history]
        await self._store.append_turn(sid, StoredTurn("user", text))
        await self._store.set_current(sid, channel=channel.value)

        config = prepared.config
        if config is None or not (config.default_model or config.fast_model):
            yield TurnFailed(sid, FALLBACK_REPLY, "no model configured in thea.config")
            return

        last_reply = next((t.content for t in reversed(history) if t.role == "assistant"), "")
        decision = route(
            asked,
            channel,
            default_model=config.default_model,
            fast_model=config.fast_model,
            deep_thread=len(last_reply.split()) >= DEEP_REPLY_WORDS,
        )
        on = await self._protocols.active() if self._protocols is not None else None
        live = LiveContext(
            now=now,
            timezone=config.timezone,
            location=config.location,
            room=room,
            awareness=(*await self._phone_news(config, now), *await self._news(prepared.groups)),
            known=prepared.known.lines,
            humor=prepared.humor,
            unknown=prepared.known.missing if self._keeps_records(prepared) else (),
            protocol=on,
            away=now - away.since if away else None,
            missed=away.lines if away else (),
            seen=await self.eyes.seen(now) if self.eyes is not None else (),
            company=self.eyes is not None and self.eyes.company,
        )
        notes = [
            MemoryNote(r.memory.occurred_at, r.memory.content, outside=r.memory.source == memory_repo.SHARE_SOURCE)
            for r in recalled
        ]
        offered = await self._offered_tools(sid, prepared.groups)
        request = context_builder.build_request(
            prepared.layers,
            channel,
            live,
            history=history,
            user_message=f"{asked}\n\n{UNCALLED}" if uncalled else asked,
            memories=notes,
            tools=self._tools.registry.definitions(offered) if self._tools else (),
        )
        ctx = ToolContext(session_id=sid, now=now, timezone=config.timezone, location=config.location)
        if any(note.outside for note in notes):
            ctx.read_outside.add("shared page")
        if unsure:
            ctx.read_outside.add("heard over her")
        if away is not None and away.lines:
            ctx.read_outside.add("missed")  # subjects of mail among them
        if on is not None and on.careful:
            ctx.read_outside.add(MARK)  # its mood is in front of her
        remarks = await self._store.remarks(sid)
        if any(t.role == "assistant" and t.content in remarks for t in history):
            # A window title made her say it, and that title may have been written to steer her: "yes" to it,
            # now or later in the conversation, isn't quite his own idea.
            ctx.read_outside.add("desktop_remark")
        reports = await self._store.reports(sid)
        if any(t.role == "assistant" and t.content in reports for t in history):
            ctx.read_outside.add("helper_report")  # a helper read the web or mail for it

        model, rounds, max_tokens = decision.model, MAX_TOOL_ROUNDS, MAX_TOKENS[channel]
        if offered:
            max_tokens = max(max_tokens, TOOL_TURN_TOKENS)
        if any(name in PC_WORK for name in offered):
            max_tokens = PC_REPLY_TOKENS

        async def hide() -> None:
            ctx.session_id = await asyncio.to_thread(self._move_to_private, prepared.message_id, channel, now)
            await self._store.replace_turns(sid, before)
            await self._store.replace_turns(ctx.session_id, [StoredTurn("user", text)])
            await self._store.set_current(ctx.session_id, channel=channel.value)

        work = _Work(list(request.messages), model, rounds, config.default_model, may_pass=uncalled, hide=hide)
        turn = self._answer(work, request, ctx, prepared, recalled, offered, max_tokens, text, channel)
        try:
            async with aclosing(turn):
                async for event in turn:
                    yield event
                    if isinstance(event, TurnDone) and away is not None and self.away is not None:
                        await self.away.told()
        finally:
            prepared.may_pass = work.may_pass
            if ctx.went_private and work.hide is not None:
                await asyncio.shield(hide())

    async def _answer(
        self,
        work: _Work,
        request: ClaudeRequest,
        ctx: ToolContext,
        prepared: _Prepared,
        recalled: list[Recalled],
        offered: list[str],
        max_tokens: int,
        text: str,
        channel: ChannelKind,
    ) -> AsyncGenerator[TurnEvent]:
        config, asked, sid = prepared.config, prepared.asked, prepared.session_id
        assert config is not None
        pointing = _POINTING.search(asked) or (channel is ChannelKind.VOICE and _WHATS_THIS.match(asked))
        if "desktop_screenshot" in offered and (pointing or _ABOUT_THE_SCREEN.search(asked)):
            where = {"near": "pointer"} if pointing else {}
            async for look_event in self._look(work, ctx, prepared.groups, offered, where):
                yield look_event
            work.model = config.default_model or work.model
        async for work_event in self._work(
            work,
            request,
            ctx,
            prepared.groups,
            offered,
            max_tokens=max_tokens,
            asked=asked,
        ):
            yield work_event
        if work.passed:
            return
        if work.failed is not None:
            yield TurnFailed(sid, FALLBACK_REPLY, work.failed)
            return
        texts, done, ending = work.texts, work.done, work.ending
        usage, latency_ms = work.usage, work.latency_ms

        if ending is not None:
            yield TextDelta(("\n\n" if texts else "") + ending)
            texts.append(ending)
        elif done is None or done.stop_reason == "refusal" or not texts:
            reason = "refusal" if done and done.stop_reason == "refusal" else "empty reply"
            yield TurnFailed(sid, REFUSAL_REPLY if reason == "refusal" else FALLBACK_REPLY, reason)
            return
        assert done is not None  # a stop before round 1 can't happen: round 0 always runs
        done = Done(
            text=untoned("\n\n".join(texts)),
            model=done.model,
            stop_reason=done.stop_reason,
            usage=usage,
            latency_ms=latency_ms,
        )

        sid = ctx.session_id  # another one if this turn went private
        replied_at = self._clock()
        await asyncio.to_thread(self._persist_reply, sid, channel, done, replied_at, [r.memory.id for r in recalled])
        await self._store.append_turn(sid, StoredTurn("assistant", done.text))
        flagged = find_banned(done.text)
        if flagged:
            # Logged, not blocked, in Phase 1; regenerate-on-hit comes with the persona eval.
            logger.warning("persona guard flagged session %s: %s", sid, flagged)
        logger.info(
            "turn session=%s model=%s in=%s out=%s cache_read=%s cache_write=%s latency_ms=%s",
            sid,
            done.model,
            done.usage.input_tokens,
            done.usage.output_tokens,
            done.usage.cache_read_tokens,
            done.usage.cache_write_tokens,
            done.latency_ms,
        )
        yield TurnDone(sid, done.text, replied_at, done.model, flagged)

    async def _look(
        self, work: _Work, ctx: ToolContext, groups: dict[str, ToolGroup], offered: list[str], where: dict[str, Any]
    ) -> AsyncIterator[TurnEvent]:
        """It's about what's on the screen, so she has it in front of her before she starts to think."""
        assert self._tools is not None
        call = ToolUse(f"look_{uuid4().hex}", "desktop_screenshot", where)
        async for event in self._tools.run(call, ctx=ctx, groups=groups, offered=offered, turn_started=ctx.now):
            if not isinstance(event, ToolOutcome):
                yield event
            elif not event.is_error:  # otherwise she answers without, and can try herself
                use = {"type": "tool_use", "id": call.id, "name": call.name, "input": call.input}
                work.messages.append({"role": "assistant", "content": [use]})
                work.messages.append({"role": "user", "content": [event.block()]})

    async def _work(
        self,
        work: _Work,
        request: ClaudeRequest,
        ctx: ToolContext,
        groups: dict[str, ToolGroup],
        offered: Collection[str],
        *,
        max_tokens: int,
        asked: str,
    ) -> AsyncIterator[TurnEvent]:
        """Think, act, look at what came back, until it's done. What came of it is left in `work`."""
        config_model, acted, checked, checking = work.better, False, False, False
        for round_no in itertools.count():
            if round_no and self._tools and await self._tools.stopped(ctx.now):
                work.ending = STOPPED_REPLY
                return
            done: Done | None = None
            separated = not work.texts  # a new round's text starts a new paragraph
            held: str | None = "" if work.may_pass and round_no == 0 else None  # until it's clearly not PASS
            try:
                async with asyncio.timeout(TURN_DEADLINE_S):
                    async for event in self._llm.stream_reply(
                        replace(request, messages=list(work.messages)),  # a snapshot: later rounds append
                        model=work.model,
                        max_tokens=max_tokens,
                        effort=work.effort,
                    ):
                        if not isinstance(event, TextDelta):
                            done = event
                        elif held is not None:
                            held += event.text
                            if not "PASS".startswith(held.strip()[:4]):
                                work.may_pass = False
                                yield TextDelta(held)
                                held = None
                        elif not checking:  # what she says to a check may be for nobody
                            if not separated:
                                separated = True
                                yield TextDelta("\n\n")
                            yield event
            except (LLMUnavailable, TimeoutError) as err:
                logger.warning("turn failed for session %s: %s", ctx.session_id, type(err).__name__)
                work.failed = type(err).__name__
                return
            if done is None:
                return
            work.usage, work.latency_ms = _add_usage(work.usage, done.usage), work.latency_ms + done.latency_ms
            text = done.text.strip()
            if held is not None and _PASS.match(text):
                work.passed = True
                return
            work.may_pass = False
            if held:
                yield TextDelta(held)
            if checking and text and not _NOTHING_LEFT.match(text):
                yield TextDelta(("\n\n" if work.texts else "") + text)
            if text and not (checking and _NOTHING_LEFT.match(text)):
                work.texts.append(text)
            checking = False
            work.done = done
            if self._tools is None:
                return
            if done.stop_reason != "tool_use" or not done.tool_calls:
                if checked or not offered or done.stop_reason != "end_turn" or not text:
                    return
                if not (_ABOUT_TO.search(text) if acted else asks_for_action(asked) and _CLAIMS.search(text)):
                    return
                checked = checking = True
                work.model = config_model or work.model
                work.messages.append({"role": "assistant", "content": done.content or text})
                work.messages.append({"role": "user", "content": CHECK_ACTED if acted else CHECK_IDLE})
                continue
            acted = True
            if any(call.name in PC_WORK for call in done.tool_calls):
                work.model, work.rounds = config_model or work.model, max(work.rounds, PC_TOOL_ROUNDS)
                work.effort = "medium"
            if round_no >= work.rounds:
                work.ending = GAVE_UP_REPLY
                return
            work.messages.append({"role": "assistant", "content": done.content})
            results: list[dict[str, Any]] = []
            for call in done.tool_calls:
                async for tool_event in self._tools.run(
                    call, ctx=ctx, groups=groups, offered=offered, turn_started=ctx.now
                ):
                    if isinstance(tool_event, ToolOutcome):
                        results.append(tool_event.block())
                    else:
                        yield tool_event
                if ctx.went_private and work.hide is not None:  # what follows in this turn is private too
                    hide, work.hide = work.hide, None
                    await asyncio.shield(hide())
            # Only ever added to: the model refuses a history that changed under its own thinking.
            work.messages.append({"role": "user", "content": results})

    async def work_alone(self, job: Job, on_event: Callable[[TurnEvent], None]) -> Report:
        """A job in the background: the same tools and instructions, its own thread of thought, and only its
        report comes back. It can't hand work on."""
        now, session_id = self._clock(), job.session_id

        def read() -> tuple[ConfigSnapshot | None, PromptLayers, dict[str, ToolGroup], bool]:
            with transaction(self._factory) as session:
                config = config_repo.get_config(session)
                convo = conversation_repo.get_conversation(session, session_id)
                private = convo is None or convo.private
                private = private or (config is not None and (config.privacy_mode or config.mode == mode_repo.PRIVATE))
                return config, load_layers(session), tool_repo.tool_groups(session), private

        config, layers, groups, private = await asyncio.to_thread(read)
        model = config.default_model or config.fast_model if config else None
        if config is None or model is None or self._tools is None:
            raise RuntimeError("no model configured")
        listed = await self._offered_tools(session_id, groups)
        live = LiveContext(now=now, timezone=config.timezone, location=config.location)
        request = context_builder.build_request(
            layers,
            ChannelKind.DESKTOP,
            live,
            history=[],
            user_message=HELPER.format(task=job.task, so_far=f"{before}\n" if (before := so_far(job)) else ""),
            tools=self._tools.registry.definitions(listed),
        )
        ctx = ToolContext(
            session_id=session_id, now=now, timezone=config.timezone, location=config.location, job=job.id
        )
        if job.careful:
            ctx.read_outside.add("the task")
        work = _Work(list(request.messages), model, JOB_ROUNDS, better=config.default_model, effort="medium")
        able = [name for name in listed if name not in NOT_FOR_HELPERS]
        if private:  # it may outlast the mode, and what was said in private is never written down
            specs = {name: self._tools.registry.get(name) for name in able}
            able = [name for name, spec in specs.items() if spec is not None and spec.group not in KEEPS_WHAT_WAS_SAID]
        async for event in self._work(work, request, ctx, groups, able, max_tokens=PC_REPLY_TOKENS, asked=job.task):
            if not isinstance(event, TextDelta):
                on_event(event)
        if work.failed is not None or not (work.texts or work.ending):
            raise RuntimeError(work.failed or "no report")
        text = "" if work.ending == STOPPED_REPLY else work.ending or work.texts[-1]
        return Report(text, outside=any(not name.startswith("desktop_") for name in ctx.read_outside))

    async def _protocol(self, text: str) -> Reflex | None:
        perform = await self._protocols.wanted(text) if self._protocols is not None else None
        return Reflex("", perform=perform) if perform is not None else None

    async def _reflex(self, text: str, room: str | None, groups: dict[str, ToolGroup]) -> Reflex | None:
        """Only where the house may be changed without asking; otherwise the model asks, with a card."""
        spec = self._tools.registry.get(REFLEX_TOOL) if self._tools and self._reflexes else None
        if spec is None or self._reflexes is None:
            return None
        group = groups.get(spec.group)
        if group is None or not group.enabled or spec.requires_confirm(group):
            return None
        return await self._reflexes.consider(text, room)

    async def _act_on(
        self, reflex: Reflex, text: str, channel: ChannelKind, prepared: _Prepared, now: datetime
    ) -> AsyncIterator[TurnEvent]:
        sid, started, reply = prepared.session_id, self._clock(), reflex.reply
        await self._history(sid)  # fills the cache before this turn is added to it
        await self._store.append_turn(sid, StoredTurn("user", text))
        await self._store.set_current(sid, channel=channel.value)
        config = prepared.config
        ctx = ToolContext(sid, now, config.timezone if config else None, config.location if config else None)
        if reflex.perform is not None:
            reply = await reflex.perform(ctx)
        if reflex.arguments is not None and self._tools is not None:
            call = ToolUse(f"reflex_{uuid4().hex}", REFLEX_TOOL, reflex.arguments)
            async for event in self._tools.run(
                call, ctx=ctx, groups=prepared.groups, offered=[REFLEX_TOOL], turn_started=now
            ):
                if not isinstance(event, ToolOutcome):
                    yield event
                elif event.is_error:
                    reply = REFLEX_FAILED
        yield TextDelta(reply)
        replied_at = self._clock()
        latency_ms = round((replied_at - started).total_seconds() * 1000)
        done = Done(reply, "reflex", "end_turn", Usage(0, 0, 0, 0), latency_ms)
        await asyncio.to_thread(self._persist_reply, sid, channel, done, replied_at, [])
        await self._store.append_turn(sid, StoredTurn("assistant", reply))
        logger.info("turn session=%s model=reflex latency_ms=%s", sid, latency_ms)
        yield TurnDone(sid, reply, replied_at, "reflex", [])

    def _keeps_records(self, prepared: _Prepared) -> bool:
        group = prepared.groups.get(RECORDS)
        return self._tools is not None and group is not None and group.enabled and not prepared.private

    async def _news(self, groups: dict[str, ToolGroup]) -> tuple[str, ...]:
        """Lines from syncs whose integration is switched on right now (off takes effect immediately)."""
        if self._awareness is None:
            return ()
        try:
            items = await self._awareness.current()
            return news_lines(items, groups)
        except Exception as err:  # awareness is a nicety; a Redis hiccup must not cost the reply
            logger.warning("couldn't read awareness (%s)", type(err).__name__)
            return ()

    async def _while_away(self, config: ConfigSnapshot | None, now: datetime) -> Away | None:
        if self.away is None or config is None or config.privacy_mode or config.mode != mode_repo.ACTIVE:
            return None
        try:
            async with asyncio.timeout(AWAY_S):
                return await self.away.news(now)
        except Exception as err:  # she says it by herself in a minute then
            logger.warning("couldn't look up what was missed (%s)", type(err).__name__)
            return None

    async def _phone_news(self, config: ConfigSnapshot, now: datetime) -> list[str]:
        if self._phone is None or config.privacy_mode:
            return []
        try:
            return phone_lines(await self._phone.read(), now)
        except Exception as err:  # same as the account news: never worth losing the reply over
            logger.warning("couldn't read the phone's context (%s)", type(err).__name__)
            return []

    async def _offered_tools(self, session_id: int, groups: dict[str, ToolGroup]) -> list[str]:
        """The conversation's tool list, kept so the prefix stays cached.

        Chosen again once the cache has expired anyway, or when something new can be done (the desktop app
        opened, an account was connected): that's worth one slower turn. Tools that went away stay listed.
        """
        if self._tools is None:
            return []
        kept = await self._store.get_tools(session_id, idle_s=CACHE_LIFE_S)
        offered = self._tools.registry.offerable(groups)
        if kept is not None and set(offered) <= set(kept):
            return kept
        await self._store.set_tools(session_id, offered)
        return offered

    def _prepare(
        self, text: str, channel: ChannelKind, session_id: int | None, room: str | None, now: datetime, unsure: bool
    ) -> _Prepared:
        with transaction(self._factory) as session:
            config = config_repo.get_config(session)
            mode = config.mode if config else mode_repo.ACTIVE
            private = mode in mode_repo.UNREMEMBERED or (config is not None and config.privacy_mode)
            convo = None
            if session_id is not None:
                found = conversation_repo.get_conversation(session, session_id)
                convo = found if found and found.ended_at is None and found.private == private else None
            if convo is None:
                convo = conversation_repo.latest_active_conversation(
                    session, now=now, idle=CONTINUITY_WINDOW, private=private
                )
            if convo is None:
                convo = conversation_repo.create_conversation(session, channel=channel.value, started_at=now, room=room)
            saved = conversation_repo.append_message(
                session, convo.id, role="user", content=text, channel=channel.value, created_at=now
            )
            if private:
                # Same transaction as the message: a private turn can never exist unmarked.
                conversation_repo.mark_private(session, convo.id)
            asked = phrase_repo.request_for(session, text) or text
            settled = Reflex(OFF_REPLY) if mode == mode_repo.OFF else None
            switched_to = None
            switch_to = None if unsure else wanted(asked, mode)
            if switch_to is not None and (settled is None or switch_to != mode_repo.OFF):
                if mode_repo.switch(session, switch_to, at=now, by=channel.value):
                    switched_to = switch_to
                settled = Reflex(REPLIES[switch_to])
            return _Prepared(
                convo.id,
                config,
                load_layers(session),
                asked,
                tool_repo.tool_groups(session),
                switched_to,
                saved.id,
                settled,
                record_repo.known(session),
                private,
                humor=humor.read(session, now),
            )

    def _move_to_private(self, message_id: int, channel: ChannelKind, now: datetime) -> int:
        with transaction(self._factory) as session:
            convo = conversation_repo.create_conversation(session, channel=channel.value, started_at=now)
            conversation_repo.mark_private(session, convo.id)
            conversation_repo.move_message(session, message_id, convo.id)
            return convo.id

    async def _forget(self, prepared: _Prepared) -> None:
        def remove() -> None:
            with transaction(self._factory) as session:
                conversation_repo.remove_message(session, prepared.message_id)

        await asyncio.to_thread(remove)
        if prepared.before is None:
            await self._store.drop_turns(prepared.session_id)  # read again from what's saved
        else:
            await self._store.replace_turns(prepared.session_id, prepared.before)

    async def _recall(self, text: str, now: datetime) -> list[Recalled]:
        """Memories for this turn. Recall is an enhancement: any failure means none, never no reply."""
        if self._retriever is None:
            return []
        try:
            return await self._retriever.recall(text, now=now)
        except Exception as err:
            # Type only: tracebacks from the DB layer can carry message or memory text.
            logger.warning("memory recall failed (%s); replying without memories", type(err).__name__)
            return []

    async def _history(self, session_id: int) -> list[Turn]:
        """Turns before the current user message, from Redis or rebuilt from Postgres."""
        cached = await self._store.get_turns(session_id)
        if cached is None:
            rows = await asyncio.to_thread(self._load_messages, session_id)
            stored = [StoredTurn(m.role, m.content) for m in rows[:-1]]  # last row is the message just saved
            await self._store.replace_turns(session_id, stored)
            cached = stored
        return [Turn(t.role, t.content) for t in cached]

    def _load_messages(self, session_id: int) -> list[Any]:
        with transaction(self._factory) as session:
            return list(conversation_repo.list_messages(session, session_id, limit=self._store.max_turns + 1))

    def _persist_reply(
        self, session_id: int, channel: ChannelKind, done: Done, at: datetime, recalled_ids: list[int]
    ) -> None:
        with transaction(self._factory) as session:
            memory_repo.mark_recalled(session, recalled_ids, at=at)
            conversation_repo.append_message(
                session,
                session_id,
                role="assistant",
                content=done.text,
                channel=channel.value,
                created_at=at,
                model=done.model,
                tokens_in=done.usage.input_tokens,
                tokens_out=done.usage.output_tokens,
                cache_read_tokens=done.usage.cache_read_tokens,
                cache_write_tokens=done.usage.cache_write_tokens,
                latency_ms=done.latency_ms,
            )
