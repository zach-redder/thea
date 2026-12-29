"""Long-lived resources shared by every request: database, Redis, Claude, the turn runner and memory.

Built once in the app lifespan (main.py) and kept on app.state. Tests inject their own.
Creating them doesn't connect anywhere; the first query or command does.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from functools import partial
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Any, Protocol
from zoneinfo import ZoneInfo

import httpx
import psutil
from fastapi import Depends, HTTPException, Request, status
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.channels.browser import BrowserLink
from thea_agent.channels.desktop import DesktopLink
from thea_agent.channels.eyes import EyesClient
from thea_agent.channels.live import (
    JobView,
    LiveChanged,
    LiveFeed,
    LiveJobs,
    LiveMode,
    LiveProtocol,
    LiveRemark,
    LiveShow,
)
from thea_agent.channels.push import Note, Notifier, SendPush, VapidKeys, notify_tools, send_web_push
from thea_agent.channels.voice import RoomVoice, VoiceClient, VoiceUnavailable
from thea_agent.core.config import Settings
from thea_agent.core.machine import machine_lines, read_machine
from thea_agent.focus.finding import Finding, Reader
from thea_agent.focus.proof import Proof
from thea_agent.focus.session import Focus, focus_tools
from thea_agent.focus.sources import GitHubTasks, MailTasks, NotionTasks, ObsidianTasks, PageTasks
from thea_agent.focus.tasks import Task, TaskBook, task_tools
from thea_agent.focus.workspace import Workspace
from thea_agent.integrations.credentials import CredentialVault
from thea_agent.integrations.directions import drive
from thea_agent.integrations.garmin import Garmin
from thea_agent.integrations.github import GROUP as GITHUB_GROUP
from thea_agent.integrations.github import GitHub, GitHubSync, MergedPullRequests, PullRequest
from thea_agent.integrations.gmail import GROUP as GMAIL_GROUP
from thea_agent.integrations.gmail import Gmail
from thea_agent.integrations.google_calendar import GROUP as CALENDAR_GROUP
from thea_agent.integrations.google_calendar import CalendarSync, Event, GoogleCalendar, OwnEvents
from thea_agent.integrations.home_assistant import GROUP as HOME_GROUP
from thea_agent.integrations.home_assistant import HomeAssistant
from thea_agent.integrations.keys import ConnectorKeys
from thea_agent.integrations.notion import GROUP as NOTION_GROUP
from thea_agent.integrations.notion import Notion
from thea_agent.integrations.oauth import AppKeys, OAuthAccounts
from thea_agent.integrations.plaid import PRODUCTION, PlaidAccounts
from thea_agent.integrations.platforms import PlatformSync
from thea_agent.integrations.web import SessionLinks
from thea_agent.llm.claude_client import ClaudeClient, Effort, LLMUnavailable, ModelT, StreamEvent, make_anthropic
from thea_agent.memory.consolidation import Consolidator
from thea_agent.memory.events import EventSync
from thea_agent.memory.extraction import Extractor, StructuredLLM
from thea_agent.memory.narrative import NarrativeRefresher
from thea_agent.memory.retrieval import Retriever
from thea_agent.memory.session_end import SessionCloser
from thea_agent.memory.tools import memory_tools
from thea_agent.memory.transcripts import Transcripts, transcript_tools
from thea_agent.memory.writer import Embedder, MemoryWriter, make_voyage
from thea_agent.runtime import switches
from thea_agent.runtime.addressed import Judge
from thea_agent.runtime.answers import Answers
from thea_agent.runtime.arrival import Arrival
from thea_agent.runtime.bookends import Bookends, Picture, picture
from thea_agent.runtime.catchup import Catchup
from thea_agent.runtime.companion import Companion, quiet_hours
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.runtime.eyes import Eyes, eyes_tools
from thea_agent.runtime.guests import Guests
from thea_agent.runtime.jobs import Job, JobRows, Jobs, Report, job_tools
from thea_agent.runtime.loop import CONTINUITY_WINDOW, LLM, TurnRunner
from thea_agent.runtime.mail_drafts import MailDrafts
from thea_agent.runtime.missed import bring_up_lights, missed, on_the_calendar
from thea_agent.runtime.modes import mode_tool
from thea_agent.runtime.moments import Moments
from thea_agent.runtime.offers import Offers
from thea_agent.runtime.preferences import preference_tools
from thea_agent.runtime.preparing import Preparing, find_files, open_on_pc
from thea_agent.runtime.protocols import Protocols, protocol_tools
from thea_agent.runtime.reception import Reception
from thea_agent.runtime.reflexes import Reflexes
from thea_agent.runtime.routines import Routines
from thea_agent.runtime.whereabouts import Whereabouts
from thea_agent.runtime.workshop import Sources, Workshop, workshop_tool
from thea_agent.scheduler.brief import MorningBrief
from thea_agent.scheduler.jobs.daily_synthesis import DailySynthesis
from thea_agent.scheduler.nudges import Nudges
from thea_agent.scheduler.reminders import ReminderBook, reminder_tools
from thea_agent.stats.collectors import CalendarLoad, GarminNumbers, GitHubActivity
from thea_agent.stats.habits import HabitBook, habit_tools
from thea_agent.stats.numbers import StatsBook, stats_tool
from thea_agent.stats.records import record_tools
from thea_agent.stats.today import TodayView
from thea_agent.tools.cards import Card
from thea_agent.tools.catalog import build_registry, make_platforms
from thea_agent.tools.desktop import app_opener, desktop_tools
from thea_agent.tools.executor import ApprovalRequested, ToolExecutor, ToolStarted
from thea_agent.tools.registry import ToolContext, ToolFailure
from thea_agent.tools.views import BuiltInView, model_tool, show_tool
from thea_contracts import Caution, Delivery, DesktopAction
from thea_db.awareness_store import AwarenessStore
from thea_db.control_store import ControlStore
from thea_db.db import make_engine, make_session_factory, transaction
from thea_db.link_store import LinkStore
from thea_db.oauth_state_store import OAuthStateStore
from thea_db.phone_store import PhoneStore
from thea_db.presence_store import PresenceStore
from thea_db.repositories import config_repo, conversation_repo, home_repo, integration_repo, mode_repo, tool_repo
from thea_db.repositories.config_repo import ConfigSnapshot
from thea_db.session_store import SessionStore, Turn
from thea_db.timing_store import TimingStore
from thea_db.transcript_store import TranscriptStore


@dataclass
class Answering:
    task: asyncio.Task[None]
    unsure: bool = False  # it may have been her own voice
    maybe: str = ""  # what was said, as long as it may not have been for her: nothing of that is saved
    acted: bool = False  # it has started a tool, so it can't be thrown away and begun again


@dataclass
class AppServices:
    engine: Engine
    session_factory: sessionmaker[Session]
    redis: Redis
    store: SessionStore
    runner: TurnRunner
    closer: SessionCloser
    nightly: DailySynthesis
    control: ControlStore
    http: httpx.AsyncClient  # shared by tools that call outside services
    vault: CredentialVault
    connected_by_key: frozenset[str]  # integrations whose key is in .env; nothing writes their rows
    accounts: OAuthAccounts
    bank: PlaidAccounts
    awareness: AwarenessStore
    habits: HabitBook
    tasks: TaskBook
    focus: Focus
    today: TodayView
    brief: MorningBrief
    stats: StatsBook
    phone: PhoneStore
    writer: MemoryWriter
    notifier: Notifier
    reminders: ReminderBook
    transcripts: Transcripts
    timings: TimingStore
    voice: VoiceClient
    presence: PresenceStore
    desktop: DesktopLink
    home: HomeAssistant
    whereabouts: Whereabouts
    syncs: list[Sync]  # background awareness jobs, one per connected integration
    live: LiveFeed
    room_turn: asyncio.Lock  # held while someone in a room is being answered
    companion: Companion
    offers: Offers
    reception: Reception
    judge: Judge
    protocols: Protocols
    finding: Finding
    preparing: Preparing
    mail_drafts: MailDrafts
    jobs: Jobs
    workshop: Workshop
    guests: Guests
    nudges: Nudges
    bookends: Bookends
    moments: Moments
    catchup: Catchup
    eyes: Eyes
    routines: Routines
    arrival: Arrival
    answers: Answers
    # Who is talking in the room right now, and with which voice, so a question on the PC can be said there too.
    room_voice: tuple[RoomVoice, str] | None = None
    answering: Answering | None = None  # the newest spoken turn
    answering_guest: Answering | None = None  # and the newest answer to someone who isn't surely Zach
    background: set[asyncio.Task[None]] = field(default_factory=set)  # answers being given in a room


logger = logging.getLogger(__name__)

HTTP_TIMEOUT_S = 10.0
REPORT_TTL_S = 4 * 60 * 60
GLANCE_S = 6.0
AHEAD_DAYS, MAX_AHEAD = 7, 20
MAX_PLACES = 4
DEFAULT_TRANSCRIPTS_DIR = Path.home() / "Documents" / "THEA" / "Transcripts"
DEFAULT_WEB_URL = "http://localhost:3000"
DEFAULT_VOICE_URL = "http://127.0.0.1:8010"
DEFAULT_VISION_URL = "http://127.0.0.1:8020"


def job_view(job: Job) -> JobView:
    kept_back = {} if job.told or job.tell_at is None else {"report": ""}  # they asked to hear it later
    return JobView.model_validate(job.model_dump(include=set(JobView.model_fields)) | kept_back)


class Sync(Protocol):
    async def run(self, now: datetime) -> None: ...


def places_to_look() -> list[str]:
    """Where his own files are: his home folder, and the drives Windows isn't on."""
    home = Path.home().drive.casefold()
    drives = [p.device for p in psutil.disk_partitions() if p.fstype and "fixed" in p.opts]
    return ["~", *(d for d in drives if not d.casefold().startswith(home))][:MAX_PLACES]


class _NoKeyLLM:
    """Stands in when ANTHROPIC_API_KEY is unset, so turns fail plainly instead of the app refusing to start."""

    async def stream_reply(
        self, request: ClaudeRequest, *, model: str, max_tokens: int, effort: Effort
    ) -> AsyncIterator[StreamEvent]:
        raise LLMUnavailable("ANTHROPIC_API_KEY is not set")
        yield  # pragma: no cover  # makes this an async generator

    async def structured(
        self, request: ClaudeRequest, *, model: str, max_tokens: int, output_format: type[ModelT]
    ) -> ModelT:
        raise LLMUnavailable("ANTHROPIC_API_KEY is not set")


async def _no_words() -> str:
    return ""


def assemble_services(
    *,
    engine: Engine,
    session_factory: sessionmaker[Session],
    redis: Redis,
    llm: LLM,
    extraction_llm: StructuredLLM,
    embedder: Embedder | None,
    http: httpx.AsyncClient | None = None,
    keys: ConnectorKeys | None = None,
    credential_key: str | None = None,
    oauth_apps: Mapping[str, AppKeys] | None = None,
    web_base_url: str = DEFAULT_WEB_URL,
    vapid: VapidKeys | None = None,
    push_send: SendPush = send_web_push,
    voice: VoiceClient | None = None,
    camera: EyesClient | None = None,
    transcripts_dir: Path = DEFAULT_TRANSCRIPTS_DIR,
) -> AppServices:
    store = SessionStore(redis)
    retriever = Retriever(session_factory, embedder)
    control = ControlStore(redis)
    http = http or httpx.AsyncClient(timeout=HTTP_TIMEOUT_S)
    keys = keys or ConnectorKeys()
    awareness = AwarenessStore(redis)

    def clock() -> datetime:
        return datetime.now(UTC)

    vault = CredentialVault(credential_key, session_factory, clock=clock)
    states = OAuthStateStore(redis)
    accounts = OAuthAccounts(oauth_apps or {}, web_base_url, vault, states, http, clock=clock)
    bank = PlaidAccounts(
        keys.plaid_client_id,
        keys.plaid_secret,
        web_base_url,
        vault,
        states,
        http,
        base_url=keys.plaid_url or PRODUCTION,
    )
    links = SessionLinks(LinkStore(redis), store)
    habits, stats, phone = HabitBook(session_factory), StatsBook(session_factory), PhoneStore(redis)
    desktop = DesktopLink(control)
    notifier = Notifier(session_factory, vapid, send=push_send, desktop=desktop.note)

    async def report(title: str, body: str) -> None:
        await notifier.notify(Note(title, body, tag="desktop-code"), ttl_s=REPORT_TTL_S)

    desktop.on_report = report
    reminders, tasks = ReminderBook(session_factory, notifier), TaskBook(session_factory)
    writer = MemoryWriter(embedder)
    transcripts = Transcripts(TranscriptStore(redis), session_factory, extraction_llm, transcripts_dir)
    jobs = Jobs(JobRows(session_factory), lambda session_id, report: tell(session_id, report), clock)
    jobs.on_change = lambda: live.publish(LiveJobs(jobs=[job_view(j) for j in jobs.all]))

    def show(view: BaseModel) -> bool:
        live.publish(LiveShow(view=view))
        return live.projected

    def on_screen(event: object) -> None:
        if isinstance(event, ApprovalRequested):
            from thea_agent.api.v1.turns import as_stream  # the API is built on this module

            live.publish(as_stream(event))

    async def lights() -> list[str]:
        return [d.id for d in await home.devices() if d.domain == "light"]

    protocols = Protocols(
        session_factory,
        redis,
        lights=lights,
        on_change=lambda name: live.publish(LiveProtocol(name=name)),
        on_moment=lambda name: live.publish(LiveProtocol(name=name, once=True)),
        on_event=on_screen,
    )

    async def remembered(text: str, now: datetime) -> list[tuple[str, datetime | None]]:
        return [(r.memory.content, r.memory.occurred_at) for r in await retriever.recall(text, now=now)]

    async def on_calendar(begin: datetime, end: datetime, query: str | None) -> list[Event]:
        return await calendar.events(begin, end, query) if await usable(CALENDAR_GROUP) else []

    async def open_prs() -> list[PullRequest]:
        if not github.configured or not await usable(GITHUB_GROUP):
            return []
        found = await github.overview()
        return [*found.mine, *found.to_review]

    async def find(words: Sequence[str], now: datetime) -> list[str]:
        if not desktop.allows(DesktopAction.FILES):
            return []
        return await find_files(desktop, await asyncio.to_thread(places_to_look), words, now)

    async def to_remind() -> list[tuple[str, datetime]]:
        return [(r.text, r.due_at) for r in await reminders.open()]

    async def to_do() -> list[Task]:
        return await tasks.open(clock())

    workshop = Workshop(
        session_factory,
        Sources(
            recall=remembered,
            events=on_calendar,
            prs=open_prs,
            find=find,
            open=lambda target, now: open_on_pc(desktop, target, now),
            reminders=to_remind,
            tasks=to_do,
            jobs=lambda: jobs.all,
            stats=stats,
        ),
        show,
    )

    own = [
        *protocol_tools(protocols),
        show_tool(show),
        model_tool(show),
        *job_tools(jobs),
        workshop_tool(workshop),
        mode_tool(session_factory, lambda mode, by: switched(mode, by), clock),
        *habit_tools(habits),
        stats_tool(stats),
        *reminder_tools(reminders),
        *task_tools(tasks),
        *notify_tools(notifier),
        *desktop_tools(desktop),
        *memory_tools(session_factory, writer, retriever),
        *preference_tools(session_factory),
        *record_tools(session_factory),
        *transcript_tools(transcripts),
    ]

    async def known_devices() -> dict[str, tuple[str, str | None]]:
        def read() -> dict[str, tuple[str, str | None]]:
            with transaction(session_factory) as session:
                return home_repo.device_names(session)

        return await asyncio.to_thread(read)

    home = HomeAssistant(keys.home_assistant_url, keys.home_assistant, http, known_devices)
    presence = PresenceStore(redis)
    whereabouts = Whereabouts(presence, phone)
    registry = build_registry(
        http,
        keys=keys,
        tokens=accounts,
        links=links,
        bank=bank,
        home=home,
        open_spotify=app_opener(desktop, "Spotify"),
        own=own,
    )
    github, calendar = GitHub(keys.github, http), GoogleCalendar(accounts, http)

    def changed(area: str, card: Card | None) -> None:
        title, detail = card or (None, None)
        live.publish(LiveChanged(area=area, title=title, detail=detail))
        if area == CALENDAR_GROUP:
            nudges.look_again()

    tools = ToolExecutor(
        registry,
        session_factory,
        control,
        clock=clock,
        on_waiting=lambda a: notifier.nudge(a, control),
        on_changed=changed,
        on_view=lambda view: live.publish(LiveShow(view=view)),
    )
    protocols.tools = tools
    today = TodayView(session_factory, calendar, habits, awareness, reminders, tasks)
    voice = voice or VoiceClient(DEFAULT_VOICE_URL, None)
    live, room_turn = LiveFeed(), asyncio.Lock()

    async def switched(mode: str, by: str) -> None:
        live.publish(LiveMode.model_validate({"mode": mode, "by": by}))
        await eyes.refresh()
        if mode != mode_repo.ACTIVE:
            companion.forget()
            offers.forget()
        if mode == mode_repo.OFF:
            await control.stop_everything(clock())
            await jobs.pause_all()

    reception = Reception(session_factory, redis)
    runner = TurnRunner(
        session_factory=session_factory,
        store=store,
        llm=llm,
        retriever=retriever,
        tools=tools,
        awareness=awareness,
        phone=phone,
        reflexes=Reflexes(home, whereabouts),
        protocols=protocols,
        on_mode=switched,
        on_heard=reception.heard,
    )

    async def work_alone(job: Job) -> Report:
        def happened(event: object) -> None:
            if isinstance(event, ToolStarted) and event.name != "job_progress":
                jobs.doing(job, event.activity)
            on_screen(event)

        return await runner.work_alone(job, happened)

    jobs.work = work_alone

    async def in_the_middle_of_something() -> bool:
        return runner.running or room_turn.locked() or await transcripts.started() is not None

    def her_voice() -> str | None:
        with transaction(session_factory) as session:
            config = config_repo.get_config(session)
            return config.voice if config else None

    async def say(text: str, delivery: Delivery | None = None) -> bool:
        """Out loud in the room, if one is listening: he has to be able to answer."""
        chosen = await asyncio.to_thread(her_voice)
        if chosen is None:
            return False
        try:
            async with room_turn:
                room = await voice.room()
                if room.room is None or not room.listening:
                    return False
                async for _ in RoomVoice(voice, room.room, uuid.uuid4().hex).synthesize(text, chosen, None, delivery):
                    pass
        except VoiceUnavailable:
            return False
        return True

    async def tell(session_id: int, report: Report) -> bool:
        """A job's report: into the conversation, onto every screen, and out loud if he can be spoken to."""

        text = report.text

        def save() -> ConfigSnapshot | None:
            nonlocal session_id
            with transaction(session_factory) as session:
                config = config_repo.get_config(session)
                if config is None or config.mode == mode_repo.OFF:
                    return None
                talk = conversation_repo.get_conversation(session, session_id)
                if talk is not None and talk.ended_at is not None and not talk.private:  # told hours later
                    now = clock()
                    current = conversation_repo.latest_active_conversation(
                        session, now=now, idle=CONTINUITY_WINDOW
                    ) or conversation_repo.create_conversation(session, channel="desktop", started_at=now)
                    session_id = current.id
                conversation_repo.append_message(
                    session, session_id, role="assistant", content=text, channel="desktop", created_at=clock()
                )
                return config

        config = await asyncio.to_thread(save)
        if config is None:
            return False
        if await store.get_turns(session_id) is not None:
            await store.append_turn(session_id, Turn("assistant", text))
        await store.add_remark(session_id, text, outside=report.outside)
        await store.set_current(session_id, channel=ChannelKind.DESKTOP.value)
        live.publish(LiveRemark(session_id=session_id, text=text))
        silent = (
            companion.company
            or config.mode == mode_repo.ASLEEP
            or config.do_not_disturb
            or quiet_hours(config, clock())
        )
        try:
            if silent or not await say(text):
                await notifier.notify(Note("THEA", text[:200], tag="job"), ttl_s=REPORT_TTL_S)
        except Exception as err:  # it's in the conversation, so it counts as told: again would be twice
            logger.warning("couldn't say a job's report (%s)", type(err).__name__)
        return True

    companion = Companion(
        session_factory,
        store,
        redis,
        extraction_llm,
        live,
        say=say,
        note=desktop.note,
        busy=in_the_middle_of_something,
        reception=reception,
        hushed=protocols.quiet,
        clock=clock,
        glance=lambda: glance(),
        knows=lambda now: coming_up(now),
    )
    offers = protocols.offers = Offers(companion, protocols, live, clock=clock)
    offers.held = lambda: focus.on
    routines = Routines(offers, protocols, companion)
    protocols.on_begun = routines.happened

    async def put_away(title: str) -> bool:
        if not desktop.allows(DesktopAction.WINDOWS):
            return False
        try:
            result = await desktop.ask(
                DesktopAction.WINDOWS,
                {"do": "minimize", "window": title},
                since=clock(),
                limit_s=10,
                caution=Caution.NONE,
            )
        except ToolFailure:
            return False
        return not isinstance(result, str) and result.status == "done"

    focus = Focus(
        session_factory,
        redis,
        extraction_llm,
        tasks,
        BrowserLink(),
        protocols,
        live,
        minimize=put_away,
        note=desktop.note,
        clock=clock,
    )
    companion.task = focus.about
    focus.opens = Workspace(session_factory, extraction_llm, desktop, focus.browser, places=places_to_look).open_for
    for spec in focus_tools(focus, tasks):
        registry.register(spec)

    async def can_speak() -> bool:
        try:
            return (await voice.room()).listening
        except VoiceUnavailable:
            return False

    async def usable(name: str) -> bool:
        """Switched on, and signed in if it needs that."""

        def read() -> bool:
            with transaction(session_factory) as session:
                group = tool_repo.tool_groups(session).get(name)
            return group is not None and group.enabled and (group.connected or name == GITHUB_GROUP)

        return await asyncio.to_thread(read)

    async def coming_events(begin: datetime, end: datetime) -> list[Event]:
        return await on_calendar(begin, end, None)

    async def signed_out() -> list[str]:
        def read() -> list[str]:
            with transaction(session_factory) as session:
                found = integration_repo.list_integrations(session)
            return [i.name for i in found if i.enabled and i.status == "expired"]

        return await asyncio.to_thread(read)

    async def page_text() -> str | None:
        """What the page he's on says, if she may see what he's doing."""

        def wanted() -> bool:
            with transaction(session_factory) as session:
                return switches.is_on(session, switches.LOOKS)

        page = await focus.browser.read() if await asyncio.to_thread(wanted) else None
        return page.text if page is not None else None

    companion.page = page_text

    async def glance() -> str | None:
        """The window he's in, as a picture. The app refuses what's private, and nothing of it is kept."""

        def wanted() -> bool:
            with transaction(session_factory) as session:
                return switches.is_on(session, switches.LOOKS)

        if not desktop.allows(DesktopAction.SCREENSHOT) or not await asyncio.to_thread(wanted):
            return None
        try:
            result = await desktop.ask(
                DesktopAction.SCREENSHOT, {"near": "front"}, since=clock(), limit_s=GLANCE_S, caution=Caution.NONE
            )
        except ToolFailure:
            return None
        return None if isinstance(result, str) or result.status != "done" else result.image

    async def coming_up(now: datetime) -> list[str]:
        """What's on the screen may clash with it."""
        config = await asyncio.to_thread(read_config)
        zone = (config.timezone if config else None) or "UTC"
        try:
            events = await coming_events(now, now + timedelta(days=AHEAD_DAYS))
        except Exception as err:  # a look without the calendar is still a look
            logger.warning("couldn't read what's coming up (%s)", type(err).__name__)
            return []
        return on_the_calendar(events, zone)[:MAX_AHEAD]

    focus.proof = Proof(session_factory, extraction_llm, focus.browser, glance=glance, events=coming_events)

    async def new_mail(since: datetime) -> list[dict[str, Any]]:
        if not await usable(GMAIL_GROUP):
            return []
        return await Gmail(accounts, http).search(f"in:inbox is:unread after:{int(since.timestamp())}", full=True)

    async def while_away(since: datetime, now: datetime) -> list[str]:
        config = await asyncio.to_thread(read_config)
        return await missed(
            since,
            now,
            timezone=(config.timezone if config else None) or "UTC",
            imperial=config is not None and config.units == "imperial",
            jobs=jobs.all,
            reminders=to_remind,
            events=coming_events,
            mail=new_mail,
            broken=signed_out,
        )

    async def lights_up(percent: int) -> None:
        if home.configured and await usable(HOME_GROUP):
            await bring_up_lights(home, percent)

    async def came_home() -> datetime | None:
        place = (await phone.read()).get("place")
        return place.since if place is not None and str(place.value).strip().casefold() == "home" else None

    catchup = runner.away = Catchup(
        companion,
        redis,
        extraction_llm,
        missed=while_away,
        lights=lights_up,
        came_home=came_home,
        show_day=lambda: live.publish(LiveShow(view=BuiltInView(name="day"))),
        switched=switched,
        clock=clock,
    )
    companion.on_here = catchup.arrived

    async def fits_what_he_wears(now: datetime) -> list[str]:
        config = await asyncio.to_thread(read_config)
        ahead, weather = await asyncio.gather(
            coming_up(now), forecast(config, now, 1) if config is not None else _no_words()
        )
        return [*ahead, *([weather] if weather else [])]

    eyes = runner.eyes = Eyes(
        companion,
        redis,
        extraction_llm,
        camera or EyesClient(DEFAULT_VISION_URL, None, http),
        live,
        due=catchup.due,
        clock=clock,
        knows=fits_what_he_wears,
    )
    for spec in eyes_tools(eyes):
        registry.register(spec)

    async def signing_in() -> list[str]:
        """The report when the PC starts has what he missed in it, so it isn't told twice."""
        lines, away = await asyncio.gather(facts(), catchup.news(clock()))
        return [*lines, *(f"While they were away: {line}" for line in (away.lines if away else ()))]

    async def facts() -> list[str]:
        """What she reports when the PC starts. Event titles stay out: it's said out loud."""
        now = clock()
        lines = [f"THEA version {version('thea-agent')}.", *machine_lines(await asyncio.to_thread(read_machine))]
        day = await today.read(now)
        tz = ZoneInfo(day.timezone)
        starts = [i.start.astimezone(tz) for i in day.agenda.items if isinstance(i.start, datetime) and i.start > now]
        if day.agenda.state == "unavailable":
            lines.append("The calendar isn't answering.")
        elif starts:
            lines.append(f"Still on the calendar today: {len(starts)}, the first at {min(starts):%H:%M}.")
        elif day.agenda.state == "ok":
            lines.append("Nothing more on the calendar today.")
        if day.reminders:
            lines.append(f"Reminders due today or overdue: {len(day.reminders)}.")
        if day.tasks:
            late = sum(1 for t in day.tasks if t.late)
            lines.append(f"Tasks for today: {len(day.tasks)}" + (f", {late} of them overdue." if late else "."))
        if due := sum(1 for h in day.habits if h.stats.due and not h.stats.today):
            lines.append(f"Habits still to do today: {due}.")

        lines += [f"{name} signed itself out and needs signing in again." for name in await signed_out()]
        if (weather := registry.get("get_weather")) is not None:
            config = await asyncio.to_thread(read_config)
            if config is not None and config.location:
                lines.append(f"They use {config.units or 'metric'} units.")
                ctx = ToolContext(0, now, config.timezone, config.location)
                try:
                    lines.append(await weather.handler({"days": 1}, ctx))
                except ToolFailure:
                    lines.append("No weather: the service isn't answering.")
        return lines

    async def forecast(config: ConfigSnapshot, now: datetime, days: int) -> str:
        weather = registry.get("get_weather")
        if weather is None or not config.location:
            return ""
        try:
            said = await weather.handler({"days": days}, ToolContext(0, now, config.timezone, config.location))
        except ToolFailure:
            return ""
        return str(said)

    async def whole_day(now: datetime) -> Picture:
        day, series, config = await asyncio.gather(
            today.read(now), stats.series(30, now), asyncio.to_thread(read_config)
        )
        tomorrow = datetime.combine(day.date + timedelta(days=1), time(), ZoneInfo(day.timezone))
        try:
            events = await coming_events(tomorrow, tomorrow + timedelta(days=1))
        except ToolFailure:
            events = []
        weather = await forecast(config, now, 2) if config else ""
        imperial = config is not None and config.units == "imperial"
        return picture(day, events, series, weather, now, imperial=imperial)

    def read_config() -> ConfigSnapshot | None:
        with transaction(session_factory) as session:
            return config_repo.get_config(session)

    def may_use(name: str, *, signed_in: bool = False) -> Callable[[], Awaitable[bool]]:
        def read() -> bool:
            with transaction(session_factory) as session:
                group = tool_repo.tool_groups(session).get(name)
            return group is not None and group.enabled and (group.connected or not signed_in)

        return lambda: asyncio.to_thread(read)

    reader = Reader(session_factory, redis, extraction_llm)
    finding = Finding(
        session_factory,
        tasks,
        [
            NotionTasks(Notion(keys.notion, http), allowed=may_use(NOTION_GROUP)),
            GitHubTasks(github, allowed=may_use(GITHUB_GROUP)),
            MailTasks(Gmail(accounts, http), reader, allowed=may_use(GMAIL_GROUP, signed_in=True)),
            ObsidianTasks(desktop, places=places_to_look),
            PageTasks(focus.browser, reader, tasks, seen=lambda: companion.seen),
        ],
        note=desktop.note,
        held=lambda: focus.on,
    )

    async def may_draft() -> bool:
        def read() -> bool:
            with transaction(session_factory) as session:
                group = tool_repo.tool_groups(session).get(GMAIL_GROUP)
            return group is not None and group.enabled and group.connected and not group.requires_confirm

        return await asyncio.to_thread(read)

    maps = keys.google_maps
    nudges = Nudges(
        session_factory,
        redis,
        notifier,
        phone,
        calendar=coming_events,
        travel=(lambda origin, destination: drive(maps, http, origin, destination)) if maps else None,
        say=partial(say, delivery="quick"),  # time to go
        busy=in_the_middle_of_something,
    )
    return AppServices(
        engine=engine,
        session_factory=session_factory,
        redis=redis,
        store=store,
        runner=runner,
        closer=SessionCloser(
            session_factory=session_factory,
            store=store,
            extractor=Extractor(extraction_llm),
            writer=writer,
            retriever=retriever,
        ),
        nightly=DailySynthesis(
            Consolidator(session_factory, embedder), NarrativeRefresher(session_factory, extraction_llm)
        ),
        control=control,
        http=http,
        vault=vault,
        connected_by_key=keys.connected(),
        accounts=accounts,
        bank=bank,
        awareness=awareness,
        habits=habits,
        tasks=tasks,
        focus=focus,
        today=today,
        brief=MorningBrief(today, notifier, session_factory, redis),
        stats=stats,
        phone=phone,
        writer=writer,
        notifier=notifier,
        reminders=reminders,
        transcripts=transcripts,
        timings=TimingStore(redis),
        voice=voice,
        live=live,
        room_turn=room_turn,
        answers=Answers(control, desktop, clock),
        companion=companion,
        offers=offers,
        reception=reception,
        judge=Judge(session_factory, redis, extraction_llm, reception, store),
        jobs=jobs,
        workshop=workshop,
        guests=Guests(session_factory, llm, clock),
        nudges=nudges,
        protocols=protocols,
        finding=finding,
        preparing=Preparing(companion, redis, extraction_llm, desktop, calendar=coming_events, places=places_to_look),
        mail_drafts=MailDrafts(companion, redis, extraction_llm, Gmail(accounts, http), allowed=may_draft),
        bookends=Bookends(
            companion, redis, extraction_llm, look=whole_day, show=lambda view: live.publish(LiveShow(view=view))
        ),
        moments=Moments(companion, redis, extraction_llm, facts=facts),
        catchup=catchup,
        eyes=eyes,
        routines=routines,
        arrival=Arrival(
            session_factory,
            redis,
            extraction_llm,
            facts=signing_in,
            can_speak=can_speak,
            busy=in_the_middle_of_something,
            keep=partial(companion.keep, outside=True),  # subjects of mail may be in it
            say=say,
            note=desktop.note,
            show_day=lambda: live.publish(LiveShow(view=BuiltInView(name="day"))),
            switched=switched,
            clock=clock,
        ),
        presence=presence,
        desktop=desktop,
        home=home,
        whereabouts=whereabouts,
        syncs=[
            GitHubSync(github, awareness, session_factory),
            CalendarSync(calendar, awareness, session_factory),
            EventSync(MergedPullRequests(github), writer, session_factory, awareness),
            EventSync(OwnEvents(calendar), writer, session_factory, awareness),
            GitHubActivity(github, session_factory),
            CalendarLoad(calendar, session_factory),
            GarminNumbers(Garmin(keys.garmin, http), session_factory),
            *(PlatformSync(p, awareness, session_factory) for p in make_platforms(http, keys)),
        ],
    )


def build_services(settings: Settings) -> AppServices:
    token = settings.thea_api_token.get_secret_value() if settings.thea_api_token else None
    http = httpx.AsyncClient(timeout=HTTP_TIMEOUT_S)
    engine = make_engine(settings.database_url)
    key = settings.anthropic_api_key
    claude: ClaudeClient | _NoKeyLLM = ClaudeClient(make_anthropic(key.get_secret_value())) if key else _NoKeyLLM()
    voyage = settings.voyage_api_key
    # No Voyage key: memory still works on keywords, entities and recency (ADR 0012).
    embedder = make_voyage(voyage.get_secret_value()) if voyage else None
    return assemble_services(
        engine=engine,
        session_factory=make_session_factory(engine),
        redis=Redis.from_url(settings.redis_url, decode_responses=True),
        llm=claude,
        extraction_llm=claude,
        embedder=embedder,
        keys=settings.connector_keys(),
        credential_key=(
            settings.credential_encryption_key.get_secret_value() if settings.credential_encryption_key else None
        ),
        oauth_apps=settings.oauth_apps(),
        web_base_url=settings.web_base_url,
        vapid=settings.vapid_keys(),
        transcripts_dir=settings.transcripts_dir or DEFAULT_TRANSCRIPTS_DIR,
        http=http,
        voice=VoiceClient(settings.voice_service_url, token),
        camera=EyesClient(settings.vision_service_url, token, http),
    )


async def close_services(services: AppServices) -> None:
    await services.focus.close()
    await services.eyes.close()
    await services.companion.close()
    await services.catchup.close()
    await services.offers.close()
    await services.jobs.close()
    await services.notifier.close()
    for task in services.background:
        task.cancel()
    await asyncio.gather(*services.background, return_exceptions=True)
    await services.http.aclose()
    await services.voice.aclose()
    await services.redis.aclose()
    services.engine.dispose()


def get_services(request: Request) -> AppServices:
    services: AppServices | None = getattr(request.app.state, "services", None)
    if services is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "THEA is still starting up")
    return services


Services = Annotated[AppServices, Depends(get_services)]
