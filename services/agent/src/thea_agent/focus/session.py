"""A focus session: one task or a few, and what doesn't belong to them goes out of the way (docs/focus.md).

The browser extension says which page is in front, the desktop app which program. Plain cases are decided by rule and
by what Zach ruled before; the fast model looks at the rest, together with the tasks. In doubt it stays. A page turns
into the task list and can be brought back; a program is minimized, never closed. What a session was spent in is kept
for the next one like it.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.browser import BrowserLink
from thea_agent.channels.live import LiveChanged, LiveFeed, LiveShow
from thea_agent.focus.proof import Proof, Sitting
from thea_agent.focus.relevance import (
    BROWSERS,
    app_at_once,
    page_at_once,
    page_key,
    program_of,
    site_of,
    worth_opening,
)
from thea_agent.focus.tasks import NotYet, Task, TaskBook, TaskError, UnknownTask, from_outside, mark_outside, pick
from thea_agent.focus.workspace import Opened
from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime.context_builder import ClaudeRequest, clean_awareness_text
from thea_agent.runtime.protocols import Protocol, Protocols
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_agent.tools.views import BuiltInView
from thea_contracts import BrowserCover, BrowserFocus, BrowserPage, BrowserTask
from thea_db.db import transaction
from thea_db.repositories import config_repo, focus_repo, mode_repo
from thea_db.repositories.config_repo import ConfigSnapshot
from thea_db.repositories.focus_repo import Ruling, SessionRow

logger = logging.getLogger(__name__)

GROUP = "focus"
PROTOCOL = "focus"
LONGEST = timedelta(hours=4)  # one that was forgotten
A_STINT = timedelta(minutes=30)  # longer in one place without a sign of life isn't work
SETTLE_S = 2.0  # a page he's only passing through needs no verdict
JUDGED_A_DAY = 400  # at a few thousandths of a cent each
DEADLINE_S = 8.0
MAX_TOKENS = 100
EXAMPLES = 12
KEPT_OUT_SHOWN = 20
MAX_TASKS = 5
UNSAID, SHORTEST_LOCK, LONGEST_LOCK = 50, 10, 240  # minutes, for a hardcore session nobody gave a length
WATCH_EVERY = timedelta(minutes=1)
CALENDAR_EVERY = timedelta(minutes=2)
LEAVE_BEFORE = timedelta(minutes=10)
CHECK_AGAIN = timedelta(minutes=1)
CHECKS = 20  # in one session

Kind = Literal["page", "app"]


class Locked(ToolFailure):
    """It's a hardcore session."""


class Verdict(BaseModel):
    verdict: Literal["fits", "unsure", "off"]
    why: str = Field(description="What it is, in two to five words, if it's off. Otherwise empty")


@dataclass(frozen=True)
class Front:
    kind: Kind
    target: str  # the address, or the program
    title: str
    key: str  # tells it from others
    tab: int = 0
    game: bool = False


@dataclass(frozen=True)
class KeptOut:
    title: str
    why: str
    at: datetime
    front: Front


@dataclass(frozen=True)
class FocusState:
    id: int
    tasks: list[Task]  # still to do
    started_at: datetime
    until: datetime | None
    kept_out: list[KeptOut]
    hardcore: bool = False
    free_for: str | None = None  # an appointment that opens a hardcore one

    @property
    def locked(self) -> bool:
        return self.hardcore and self.free_for is None


@cache
def _instructions() -> str:
    return (Path(__file__).parent / "judge.md").read_text(encoding="utf-8").strip()


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Focus:
    def __init__(
        self,
        factory: sessionmaker[Session],
        redis: Redis,
        llm: StructuredLLM,
        tasks: TaskBook,
        browser: BrowserLink,
        protocols: Protocols,
        live: LiveFeed,
        *,
        minimize: Callable[[str], Awaitable[bool]],
        note: Callable[[str, str, str], Awaitable[bool]],
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._factory = factory
        self._redis = redis
        self._llm = llm
        self._tasks = tasks
        self.browser = browser
        self._protocols = protocols
        self._live = live
        self._minimize = minimize
        self._note = note
        self._clock = clock
        self.settle_s = SETTLE_S
        self._on: SessionRow | None = None
        self._loaded = False  # whether one from before a restart was looked for
        self._front: Front | None = None
        self._since: datetime | None = None
        self._verdicts: dict[tuple[str, str], Verdict] = {}
        self._allowed: set[tuple[str, str]] = set()
        self._kept_out: deque[KeptOut] = deque(maxlen=KEPT_OUT_SHOWN)
        self._looking: asyncio.Task[None] | None = None
        self.opens: Callable[[Sequence[Task], datetime], Awaitable[Opened]] | None = None  # focus/workspace.py
        self._opening: asyncio.Task[None] | None = None
        protocols.alongside = self._with_protocol
        self.proof: Proof | None = None
        tasks.guard = self._guard
        self._free_for: str | None = None
        self._brought_back = 0
        self._checked: dict[int, datetime] = {}
        self._checks = 0
        self._checking: set[int] = set()
        self._watched: datetime | None = None
        self._asked_calendar: datetime | None = None
        self._watching: asyncio.Task[None] | None = None

    # --- the session

    @property
    def on(self) -> bool:
        return self._on is not None

    async def _session(self) -> SessionRow | None:
        if not self._loaded:
            self._on = await asyncio.to_thread(self._read_current)
            self._loaded = True
        return self._on

    def _read_current(self) -> SessionRow | None:
        with transaction(self._factory) as session:
            return focus_repo.current(session)

    async def _of(self, on: SessionRow, now: datetime) -> list[Task]:
        by_id = {t.id: t for t in await self._tasks.open(now)}
        return [by_id[i] for i in on.task_ids if i in by_id]

    async def state(self) -> FocusState | None:
        on = await self._session()
        if on is None:
            return None
        tasks = await self._of(on, self._clock())
        kept = list(self._kept_out)[::-1]
        return FocusState(on.id, tasks, on.started_at, on.until_at, kept, on.hardcore, self._free_for)

    async def about(self) -> str | None:
        """What he's working on, in words. None: no session is on."""
        state = await self.state()
        if state is None or not state.tasks:
            return None
        return "; ".join(t.title + (f" ({t.notes or t.project})" if t.notes or t.project else "") for t in state.tasks)

    async def suggestion(self, now: datetime) -> Task | None:
        """What presses most; the list is in that order."""
        return next(iter(await self._tasks.open(now)), None)

    def _hold(self, on: SessionRow | None) -> None:
        """Raises if he can't leave this one yet."""
        if on is not None and on.hardcore and self._free_for is None:
            raise Locked(
                "This is a hardcore session. It ends when its time is up or its tasks are really done, not before."
            )

    async def start(
        self, task_ids: Sequence[int], now: datetime, *, minutes: int | None = None, hardcore: bool = False
    ) -> FocusState:
        ids = list(dict.fromkeys(task_ids))[:MAX_TASKS]
        open_ = {t.id: t for t in await self._tasks.open(now)}
        if not ids or not open_.keys() >= set(ids):
            raise UnknownTask
        before = await self._session()
        self._hold(before)
        if hardcore and minutes is None:  # nobody is locked in without an end
            guessed = sum(open_[i].minutes or 0 for i in ids) or UNSAID
            minutes = min(max(guessed, SHORTEST_LOCK), LONGEST_LOCK)
        await self._spent()
        until = now + timedelta(minutes=minutes) if minutes else None

        def write() -> SessionRow:
            with transaction(self._factory) as session:
                return focus_repo.start(session, ids, at=now, until=until, hardcore=hardcore)

        self._on = await asyncio.to_thread(write)
        self._forget()
        active = await self._protocols.active()
        if active is None or active.name != PROTOCOL:
            try:
                await self._protocols.begin(PROTOCOL, ToolContext(0, now, None, None))
            except ToolFailure:  # he took that protocol away; the session is fine without
                pass
        await self._tell()
        self._live.publish(LiveShow(view=BuiltInView(name="focus")))
        state = await self.state()
        if state is None:
            raise ToolFailure("The session ended right away.")
        if self._front is not None:
            self._look(self._front)
        new = [t for t in state.tasks if before is None or t.id not in before.task_ids]
        if self.opens is not None and new:
            self._opening = asyncio.create_task(self._open(self.opens, new, now))
        return state

    async def _open(
        self, opens: Callable[[Sequence[Task], datetime], Awaitable[Opened]], tasks: list[Task], now: datetime
    ) -> None:
        try:
            done = await opens(tasks, now)
            self._allowed.update(("page", page_key(url)) for url in done.pages)
            if done.titles:
                await self._note("Focus", f"Opened {', '.join(done.titles)}.", "focus")
        except Exception as err:  # the session is fine without; the type only, never a title
            logger.warning("couldn't open the workspace (%s)", type(err).__name__)

    async def opened(self) -> None:
        if self._opening is not None:
            await asyncio.gather(self._opening, return_exceptions=True)

    async def end(self, now: datetime | None = None) -> str:
        """In words how it went, for her to say or show. A hardcore one can't be ended by asking."""
        self._hold(await self._session())
        return await self._over(now)

    async def _over(self, now: datetime | None = None) -> str:
        on = await self._session()
        if on is None:
            return "There's no session on."
        await self._spent()
        now = now or self._clock()

        def write() -> None:
            with transaction(self._factory) as session:
                focus_repo.end(session, at=now)

        self._on = None
        await asyncio.to_thread(write)
        out = len({k.front.key for k in self._kept_out})
        self._forget()
        self._since = None
        active = await self._protocols.active()
        if active is not None and active.name == PROTOCOL:
            await self._protocols.end(ToolContext(0, now, None, None))
        await self._tell()
        minutes = round((now - on.started_at).total_seconds() / 60)
        kept = f", {out} distraction{'' if out == 1 else 's'} kept out" if out else ""
        return f"Session over: {minutes} minute{'' if minutes == 1 else 's'}{kept}."

    def _forget(self) -> None:
        self._verdicts.clear()
        self._allowed.clear()
        self._kept_out.clear()
        self._free_for, self._watched, self._asked_calendar = None, None, None
        self._brought_back = self._checks = 0
        self._checked.clear()
        if self._watching is not None:
            self._watching.cancel()
        self._watching = None
        if self.proof is not None:
            self.proof.forget()
        if self._looking is not None and self._looking is not asyncio.current_task():
            self._looking.cancel()
        self._looking = None
        if self._opening is not None:
            self._opening.cancel()
        self._opening = None

    async def _with_protocol(self, protocol: Protocol, begun: bool, now: datetime) -> str:
        """The focus protocol and a session go together, whichever came first."""
        on = await self._session()
        if not begun or protocol.name != PROTOCOL:
            if on is not None and on.hardcore and self._free_for is None:
                return "The hardcore session stays on."
            return await self._over() if on is not None else ""
        if on is not None:
            return ""
        best = await self.suggestion(now)
        if best is None:
            return "Tell me the task and I'll keep the rest away."
        await self.start([best.id], now)
        # Other people's words, and nothing here could mark them as such.
        return "On the first task on the list." if from_outside(best) else f"On {best.title}."

    async def fire(self, now: datetime) -> None:
        """Every few seconds: ends it when it's time, and keeps the browser's list up to date."""
        on = await self._session()
        if on is None:
            return
        left = await self._of(on, now)
        over = now >= min(on.until_at or on.started_at + LONGEST, on.started_at + LONGEST)
        if over or not left:
            said = await self._over(now)
            await self._note("Focus", said if left else f"All done. {said}", "focus")
            return
        if on.hardcore:
            await self._mind(on, now)
        await self._tell()

    # --- hardcore

    async def _mind(self, on: SessionRow, now: datetime) -> None:
        if self.proof is None:
            return
        if self._watched is None or now - self._watched >= WATCH_EVERY:
            self._watched = now
            if self._watching is None or self._watching.done():
                self._watching = asyncio.create_task(self.watch())
        if self._asked_calendar is None or now - self._asked_calendar >= CALENDAR_EVERY:
            self._asked_calendar = now
            before, self._free_for = self._free_for, await self.proof.appointment(on, now, ahead=LEAVE_BEFORE)
            if self._free_for is not None and before is None:
                await self._note("Focus", f"{self._free_for} is coming up. You can end the session for it.", "focus")
            if self._free_for != before:
                self._live.publish(LiveChanged(area=GROUP))

    async def watch(self) -> None:
        """Keeps the last look at the work, for when he says it's done."""
        front = self._front
        if self.proof is None or front is None or self._since is None or not worth_opening(front.kind, front.target):
            return
        try:
            await self.proof.look(front.kind == "page", self._clock())
        except Exception as err:  # nobody waits for this
            logger.warning("couldn't look at the work (%s)", type(err).__name__)

    async def _guard(self, task_id: int, what: str, now: datetime, said: str | None) -> None:
        """In a hardcore session its tasks are done when they are, and stay what they were."""
        on = await self._session()
        if on is None or not on.hardcore or self._free_for is not None or task_id not in on.task_ids:
            return
        task = next((t for t in await self._of(on, now) if t.id == task_id), None)
        if task is None:  # done already
            return
        if what == "removed":
            raise TaskError("Not in a hardcore session: this task is what it's about.")
        if what == "changed":
            raise TaskError("In a hardcore session the task stays as it is.")
        if self.proof is None:
            return
        last = self._checked.get(task_id)
        if task_id in self._checking:
            raise NotYet("I'm still looking at it.")
        if self._checks >= CHECKS or (not said and last is not None and now - last < CHECK_AGAIN):
            raise NotYet("I just looked. Keep going, and ask again in a minute or tell me what you did.")
        self._checking.add(task_id)
        self._checked[task_id] = now
        self._checks += 1
        try:
            await self._spent_so_far()
            await self.watch()
            out = len({k.front.key for k in self._kept_out})
            check = await self.proof.check(task, Sitting(on, out, self._brought_back), now, said)
        finally:
            self._checking.discard(task_id)
        if not check.done:
            why = check.why or "It doesn't look done."
            raise NotYet(f"Not yet. {why} If I missed something, tell me what you did.")

    async def done_there(self, task_id: int) -> None:
        """He checked one off in the browser."""
        now = self._clock()
        try:
            await self._tasks.settle(task_id, "done", now)
        except NotYet as err:
            await self._note("Focus", str(err), "focus")
        except TaskError:  # gone in the meantime
            pass
        else:
            await self.fire(now)
        await self.browser.send(self.browser.told)  # the page shows it checked; it may not be

    async def _spent_so_far(self) -> None:
        counting = self._since is not None
        await self._spent()
        if counting:
            self._since = self._clock()

    async def _tell(self) -> None:
        on = await self._session()
        if on is None:
            focus = BrowserFocus(on=False)
        else:
            now = self._clock()
            open_ = await self._tasks.open(now)
            by_id = {t.id: t for t in open_}
            mine = [by_id[i] for i in on.task_ids if i in by_id]
            others = [t for t in open_ if t.pressing and t.id not in on.task_ids]
            focus = BrowserFocus(
                on=True,
                tasks=_short(mine),
                others=_short(others),
                until=on.until_at,
                hardcore=on.hardcore and self._free_for is None,
            )
        if await self.browser.tell(focus):
            self._live.publish(LiveChanged(area=GROUP))

    # --- what's in front

    def page_in_front(self, page: BrowserPage) -> None:
        if not page.url.startswith(("http://", "https://", "file://")):  # another program, or the browser's own page
            if self._front is not None and self._front.kind == "page":
                self._look(None)
            return
        self._look(Front("page", page.url, page.title, page_key(page.url), page.tab))

    def app_in_front(self, app: str, title: str, game: bool = False) -> None:
        if not app:
            self._look(None)  # away, or something private
        elif program_of(app) not in BROWSERS or not self.browser.connected:
            self._look(Front("app", app.casefold(), title, program_of(app), game=game))

    def _look(self, front: Front | None) -> None:
        if self._looking is not None:
            self._looking.cancel()
        self._looking = asyncio.create_task(self._arrive(front))

    async def settled(self) -> None:
        if self._looking is not None:
            await asyncio.gather(self._looking, return_exceptions=True)

    async def close(self) -> None:
        if self._looking is not None:
            self._looking.cancel()
        if self._opening is not None:
            self._opening.cancel()
        await self.settled()
        await self.opened()

    async def _arrive(self, front: Front | None) -> None:
        try:
            await self._spent()
            self._front = front
            on = await self._session()
            if on is None or front is None:
                return
            self._since = self._clock()
            verdict = await self._judge(on, front)
            if verdict is not None and verdict.verdict == "off" and self._on is on:
                self._since = None  # not part of the work
                await self._keep_out(front, verdict.why)
        except Exception as err:  # nobody waits for this; the type only, never the title
            logger.warning("couldn't look at what's in front (%s)", type(err).__name__)

    async def _spent(self) -> None:
        """Adds the time in what was in front until now."""
        on, front, since, now = self._on, self._front, self._since, self._clock()
        self._since = None
        if on is None or front is None or since is None:
            return
        seconds = int(min(now - since, A_STINT).total_seconds())
        if seconds < 1:
            return

        def write() -> None:
            with transaction(self._factory) as session:
                config = config_repo.get_config(session)
                if config is not None and not config.privacy_mode and config.mode not in mode_repo.UNREMEMBERED:
                    focus_repo.used(session, on.id, front.kind, front.target, front.title, seconds, at=now)

        await asyncio.to_thread(write)

    async def _judge(self, on: SessionRow, front: Front) -> Verdict | None:
        same = (front.kind, front.key)
        if same in self._allowed:
            return None
        tasks = await self._of(on, self._clock())
        words = [f"{t.title} {t.project or ''}" for t in tasks]
        if front.kind == "page":
            plain = page_at_once(front.target, front.title, words)
        else:
            plain = app_at_once(front.target, front.title, front.game, words)
        lasting = [("site", site_of(front.target))] if front.kind == "page" else []
        if lasting and plain is None:  # a feed that was fine once is a feed again next time
            lasting.append(("page", front.key))

        def read() -> tuple[ConfigSnapshot | None, bool | None, list[Ruling]]:
            with transaction(self._factory) as session:
                ruled = focus_repo.last_ruling(session, lasting) if lasting else None
                return config_repo.get_config(session), ruled, focus_repo.rulings(session, limit=EXAMPLES)

        config, ruled, before = await asyncio.to_thread(read)
        if ruled:
            return None
        if (known := self._verdicts.get(same)) is not None:
            return known
        if plain is not None:
            return None if plain else Verdict(verdict="off", why="")
        await asyncio.sleep(self.settle_s)
        found = await self._ask(tasks, front, before, config)
        if found is not None:
            self._verdicts[same] = found
        return found

    async def _ask(
        self, tasks: list[Task], front: Front, before: list[Ruling], config: ConfigSnapshot | None
    ) -> Verdict | None:
        model = (config.fast_model or config.default_model) if config else None
        if config is None or model is None or config.privacy_mode:
            return None
        if not await self._one_more(self._clock().astimezone(ZoneInfo(config.timezone or "UTC")).date()):
            return None
        try:
            async with asyncio.timeout(DEADLINE_S):
                found = await self._llm.structured(
                    _request(tasks, front, before), model=model, max_tokens=MAX_TOKENS, output_format=Verdict
                )
        except (LLMUnavailable, TimeoutError) as err:
            logger.warning("couldn't judge what's in front (%s)", type(err).__name__)
            return None
        return Verdict(verdict=found.verdict, why=" ".join(found.why.split())[:60])

    async def _one_more(self, day: date) -> bool:
        key = f"focus:judged:{day}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, 2 * 24 * 3600)
            count, _ = await pipe.execute()
        return int(count) <= JUDGED_A_DAY

    async def _keep_out(self, front: Front, why: str) -> None:
        self._kept_out.append(KeptOut(front.title or front.key, why, self._clock(), front))
        if front.kind == "page":
            await self.browser.send(BrowserCover(tab=front.tab, url=front.target, title=front.title, why=why))
        elif program_of(front.target) in BROWSERS:  # the tab can't be reached, and other tabs may be for work
            await self._note("Focus", f"{why or front.title}? That's not the task.", "focus")
        elif await self._minimize(front.title):
            await self._note("Focus", f"I put {front.title} away. Say it's fine to keep it.", "focus")
        self._live.publish(LiveChanged(area=GROUP))

    # --- what Zach says about it

    async def fine(self, url: str, title: str, *, whole_site: bool = False) -> None:
        """A page belongs after all."""
        key, on = page_key(url), await self._session()
        if on is not None and on.hardcore:
            if await self._plainly_off(on, Front("page", url, title, key)):
                await self._note("Focus", "Not in a hardcore session. That one can wait.", "focus")
                return
            self._brought_back += 1
            whole_site = False
        self._allowed.add(("page", key))
        await self._rule("site" if whole_site else "page", site_of(url) if whole_site else key, title, True)

    async def _plainly_off(self, on: SessionRow, front: Front) -> bool:
        """A feed, a game, streaming: nothing one could be wrong about."""
        words = [f"{t.title} {t.project or ''}" for t in await self._of(on, self._clock())]
        if front.kind == "page":
            return page_at_once(front.target, front.title, words) is False
        return app_at_once(front.target, front.title, front.game, words) is False

    async def fine_last(self, *, whole_site: bool = False) -> str | None:
        """What was kept out last belongs after all. What it was, if there was anything."""
        if not self._kept_out:
            return None
        front, on = self._kept_out[-1].front, await self._session()
        if on is not None and on.hardcore and await self._plainly_off(on, front):
            raise Locked("Not in a hardcore session. That one can wait.")
        self._kept_out.pop()
        if front.kind == "page":
            await self.fine(front.target, front.title, whole_site=whole_site)
        else:
            self._allowed.add(("app", front.key))
            await self._rule("app", front.key, front.title, True)
        self._live.publish(LiveChanged(area=GROUP))
        return front.title or front.key

    async def off_now(self) -> str | None:
        """What's in front doesn't belong. What it was, if it's known."""
        front = self._front
        if self._on is None or front is None:
            return None
        self._allowed.discard((front.kind, front.key))
        self._verdicts[(front.kind, front.key)] = Verdict(verdict="off", why="You said so")
        await self._rule(front.kind, front.key, front.title, False)
        self._since = None
        await self._keep_out(front, "You said so")
        return front.title or front.key

    async def _rule(self, kind: str, target: str, title: str, fits: bool) -> None:
        now, on = self._clock(), await self._session()
        tasks = "; ".join(t.title for t in await self._of(on, now)) if on is not None else ""

        def write() -> None:
            with transaction(self._factory) as session:
                config = config_repo.get_config(session)
                if config is not None and not config.privacy_mode:
                    focus_repo.rule(session, Ruling(kind, target, title, fits, tasks), at=now)

        await asyncio.to_thread(write)


def _short(tasks: Sequence[Task]) -> list[BrowserTask]:
    return [BrowserTask(id=t.id, title=t.title, due_on=t.due_on, late=t.late) for t in tasks]


def _request(tasks: list[Task], front: Front, before: list[Ruling]) -> ClaudeRequest:
    def about(task: Task) -> str:
        more = "; ".join(m for m in (task.project, task.notes) if m)
        return clean_awareness_text(task.title + (f" ({more})" if more else ""), 400)

    ruled = [
        f"- {'fits' if r.fits else 'off'}: {clean_awareness_text(r.title or r.target)} [{r.kind}] "
        f"while on: {clean_awareness_text(r.tasks)}"
        for r in before
    ]
    what = (
        f"Page: {front.title}\nAddress: {front.target[:300]}"
        if front.kind == "page"
        else (f"Program: {front.target}\nWindow: {front.title}")
    )
    parts = [
        "<tasks>",
        *(f"- {about(t)}" for t in tasks),
        "</tasks>",
        *(["<ruled_before>", *ruled, "</ruled_before>"] if ruled else []),
        "<opened>",
        *(clean_awareness_text(part, 400) for part in what.split("\n")),
        "</opened>",
    ]
    return ClaudeRequest(
        system=[{"type": "text", "text": _instructions()}], messages=[{"role": "user", "content": "\n".join(parts)}]
    )


def focus_tools(focus: Focus, book: TaskBook) -> list[ToolSpec]:
    async def start(args: dict[str, Any], ctx: ToolContext) -> str:
        chosen: list[Task] = []
        for said in args.get("tasks") or []:
            open_ = await book.open(ctx.now)
            try:
                chosen.append(pick(str(said), open_))
            except TaskError:
                if any(str(said).casefold() in t.title.casefold() for t in open_):
                    mark_outside(ctx, open_, "focus_start")
                    raise  # several could be meant
                chosen.append(await book.add(str(said), ctx.now))
        if not chosen:
            best = await focus.suggestion(ctx.now)
            if best is None:
                raise ToolFailure("The task list is empty. Ask what they want to work on.")
            chosen = [best]
        hard, ids = args.get("hardcore") is True, [t.id for t in chosen]
        state = await focus.start(ids, ctx.now, minutes=args.get("minutes"), hardcore=hard)
        mark_outside(ctx, state.tasks, "focus_start")
        end = f" until {state.until.astimezone(ZoneInfo(ctx.timezone or 'UTC')):%H:%M}" if state.until else ""
        if state.hardcore:
            end += ", hardcore: nothing ends it before that but the work being done"
        missing = "" if focus.browser.connected else " The browser extension isn't connected, so tabs stay open."
        return f"Started{end}, on: {'; '.join(t.title for t in state.tasks)}.{missing}"

    async def change(args: dict[str, Any], ctx: ToolContext) -> str:
        state = await focus.state()
        if state is None:
            raise ToolFailure("There's no focus session on.")
        mark_outside(ctx, state.tasks, "focus_change")
        match args["do"]:
            case "end":
                return await focus.end()
            case "allow" | "allow_site":
                what = await focus.fine_last(whole_site=args["do"] == "allow_site")
                if what is None:
                    raise ToolFailure("Nothing was put away.")
                return f"{what} may stay. They can open it again."
            case "off":
                what = await focus.off_now()
                if what is None:
                    raise ToolFailure("I can't tell what's in front right now.")
                return f"Put away: {what}"
        minutes = round((ctx.now - state.started_at).total_seconds() / 60)
        kept = "; ".join(k.title for k in state.kept_out[:5]) or "nothing"
        return f"{minutes} min in, on: {'; '.join(t.title for t in state.tasks)}. Kept out: {kept}."

    async def read(args: dict[str, Any], ctx: ToolContext) -> str:
        page = await focus.browser.read()
        if page is None:
            raise ToolFailure("No page I can read is in front: none is open, or it's a private one.")
        return f"{page.title}\n{page.url}\n\n{page.text}"

    text = {"type": "string", "minLength": 1, "maxLength": 200, "pattern": r"\S"}
    return [
        ToolSpec(
            name="focus_start",
            group=GROUP,
            description=(
                "Start a focus session on one or a few of Zach's tasks: what they need opens by itself, the rest "
                "goes out of the way. "
                "Also to switch to another task. Without tasks it takes the one that presses most."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "tasks": {
                        "type": "array",
                        "items": {**text, "description": "Words from the task, or a new one"},
                        "maxItems": MAX_TASKS,
                    },
                    "minutes": {"type": "integer", "minimum": 5, "maximum": 240, "description": "Only if he says."},
                    "hardcore": {
                        "type": "boolean",
                        "description": "Only if he asks for hardcore or to be locked in: he can't end it then until "
                        "the time is up or the task is really done.",
                    },
                },
            },
            handler=start,
            writes=True,
            act_then_tell=True,
            activity="Starting a focus session",
        ),
        ToolSpec(
            name="page_read",
            group=GROUP,
            outside=True,
            description=(
                "The text of the page Zach has open in the browser right now, for when they ask about it or it holds "
                "what they need."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=read,
            activity="Reading the page",
            is_available=lambda: focus.browser.connected,
        ),
        ToolSpec(
            name="focus_change",
            group=GROUP,
            description=(
                "The focus session that's on. end; allow what was put away last (it belongs after all), or allow_site "
                "for that whole site from now on; off: what's in front is a distraction; status."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "do": {"type": "string", "enum": ["end", "allow", "allow_site", "off", "status"]},
                },
                "required": ["do"],
            },
            handler=change,
            writes=True,
            act_then_tell=True,
            outside=True,  # titles of pages are other people's words
            activity="Minding the focus session",
        ),
    ]
