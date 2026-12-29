"""The workshop: everything she has on one thing, spread out over the screens (ADR 0030).

A project, a person, a goal, a place, a kind of record, or an area like health or the wardrobe. What's in the
database is there at once; accounts and the PC's files follow as they answer, and one that doesn't is left out.
It only goes to Zach's own screens. The model hears what is up there, not what it says.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import PureWindowsPath
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.focus.tasks import Task
from thea_agent.integrations.github import PullRequest
from thea_agent.integrations.google_calendar import Event
from thea_agent.runtime.jobs import Job
from thea_agent.runtime.preparing import rank
from thea_agent.stats.numbers import Area, Series, StatsBook
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import record_repo
from thea_db.repositories.record_repo import Record

logger = logging.getLogger(__name__)

GROUP = "herself"
MOST_ROWS, MOST_PANELS = 8, 12
AHEAD, BACK = timedelta(days=60), timedelta(days=14)
TREND_DAYS = 30
SOURCE_S, FILES_S = 8.0, 20.0
MAX_TOPIC = 120

# Kinds shown as tiles to choose from, and the names people use for them.
_CHOICES = {"projects": "Projects", "people": "People", "goals": "Goals", "places": "Places", "interests": "Interests"}
_AREAS = {
    "health": ("Health", "Sleep, movement and body"),
    "wardrobe": ("Wardrobe", "Clothes, shoes and outfits"),
    "home": ("Home", "Rooms, devices and things"),
    "routines": ("Routines", "What repeats"),
    "skills": ("Skills", "What you can do and are learning"),
    "profile": ("You", "Who you are, as she knows it"),
}
_AREA_KINDS = {
    "wardrobe": ("outfits", "clothing", "shoes", "accessories", "jewelry"),
    "home": ("rooms", "devices", "items", "supplies", "food"),
    "profile": ("profile", "personality", "style", "situation"),
}
_MEANS = {
    "health": "health healthy fitness sleep sleeping slept steps exercise running runs run training weight body heart",
    "wardrobe": "wardrobe clothes clothing outfits outfit wear",
    "home": "home apartment house studio flat devices rooms",
    "profile": "me myself profile",
}
_FILLER = frozenset(
    "a an the my our your me i i've ive about for of on in with everything all stuff info information project person "
    "goal place workshop view show open how been what is".split()
)


class WorkshopRow(BaseModel):
    label: str
    value: str = ""
    at: datetime | date | None = None
    topic: str | None = None  # has a workshop of its own
    opens: str | None = None  # can be opened on the PC; only means something to `Workshop.launch`


class Trend(BaseModel):
    value: float
    previous: float | None
    unit: str | None
    how: Literal["average", "total", "latest"]
    since: date
    points: list[float | None]  # one a day, up to today


class Panel(BaseModel):
    id: str
    title: str
    look: Literal["facts", "list", "tiles", "trend"]
    rows: list[WorkshopRow] = []
    trend: Trend | None = None


class WorkshopView(BaseModel):
    kind: Literal["workshop"] = "workshop"
    topic: str | None  # None: the choice of what to spread out
    title: str
    panels: list[Panel]
    more: bool = False  # joins the panels that are up already
    closed: bool = False


@dataclass(frozen=True)
class Sources:
    recall: Callable[[str, datetime], Awaitable[Sequence[tuple[str, datetime | None]]]]
    events: Callable[[datetime, datetime, str | None], Awaitable[list[Event]]]
    prs: Callable[[], Awaitable[list[PullRequest]]]
    find: Callable[[Sequence[str], datetime], Awaitable[list[str]]]
    open: Callable[[str, datetime], Awaitable[bool]]
    reminders: Callable[[], Awaitable[Sequence[tuple[str, datetime]]]]
    tasks: Callable[[], Awaitable[Sequence[Task]]]
    jobs: Callable[[], Sequence[Job]]
    stats: StatsBook


def _words(text: str) -> list[str]:
    words = re.findall(r"[\w']+", text.casefold())
    return [w for w in words if w not in _FILLER] or words


def _name(record: Record) -> str:
    return str(record.fields.get(record_repo.fields_of(record.kind)[0]) or record.kind)


def _said(value: Any) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return ", ".join(_said(v) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{k}: {_said(v)}" for k, v in value.items())
    return str(value)


def _facts(record: Record, panel_id: str, title: str) -> Panel:
    single = record.kind in record_repo.SINGLE
    name = None if single else record_repo.fields_of(record.kind)[0]
    rows = [
        WorkshopRow(label=field.replace("_", " ").capitalize(), value=_said(value))
        for field, value in record.fields.items()
        if field != name
    ]
    return Panel(id=panel_id, title=title, look="facts", rows=rows[: MOST_ROWS + 4])


def _tile(record: Record) -> WorkshopRow:
    detail = next(
        (record.fields[f] for f in ("status", "relationship_type", "category", "type") if f in record.fields), ""
    )
    return WorkshopRow(label=_name(record), value=_said(detail), topic=f"{record.kind}:{_name(record)}")


def _trend(series: Series) -> Panel:
    m = series.measure
    trend = Trend(
        value=series.value,
        previous=series.previous,
        unit=m.unit,
        how=m.how,
        since=series.points[0][0],
        points=[v for _, v in series.points],
    )
    return Panel(id=f"{m.area.value}:{m.name}", title=m.label, look="trend", trend=trend)


@dataclass(frozen=True)
class _Topic:
    key: str
    title: str
    words: list[str]  # to look for in accounts and files
    panels: list[Panel]
    record: Record | None = None


class Workshop:
    def __init__(self, factory: sessionmaker[Session], sources: Sources, show: Callable[[WorkshopView], bool]) -> None:
        """`show` says whether a screen was there to show it on."""
        self._factory = factory
        self._sources = sources
        self.show = show
        self._rest: asyncio.Task[None] | None = None
        self._opens: dict[str, str] = {}

    async def open(self, topic: str | None, now: datetime) -> WorkshopView:
        wanted = " ".join((topic or "").split())[:MAX_TOPIC]
        if not wanted:
            view = await asyncio.to_thread(self._choice)
            self._begin(view)
            return view
        area = self._area(wanted)
        if area == "health":
            view = WorkshopView(topic="health", title="Health", panels=await self._numbers(now))
            if not view.panels:
                raise ToolFailure("There are no health numbers yet.")
            self._begin(view)
            return view
        found = await asyncio.to_thread(self._look_up, wanted, area)
        if found is None:  # not a record of its own, so it's whatever mentions it
            found = _Topic(wanted, wanted[:1].upper() + wanted[1:], _words(wanted), [])
        panels = found.panels
        if area is None:
            panels = [*panels, *await self._at_hand(found, now)]
            if not panels:
                raise ToolFailure(f"There's nothing about {wanted} to spread out.")
        view = WorkshopView(topic=found.key, title=found.title, panels=panels[:MOST_PANELS])
        self._begin(view)
        if area is None:
            self._rest = asyncio.create_task(self._follow(found, view, now))
        return view

    def _begin(self, view: WorkshopView) -> None:
        if self._rest is not None:
            self._rest.cancel()
            self._rest = None
        self._opens.clear()
        if not self.show(view):
            raise ToolFailure("The hologram isn't open on the PC, so there's nowhere to spread it out.")

    def close(self) -> None:
        if self._rest is not None:
            self._rest.cancel()
            self._rest = None
        self.show(WorkshopView(topic=None, title="", panels=[], closed=True))

    async def settled(self) -> None:
        if self._rest is not None:
            await asyncio.gather(self._rest, return_exceptions=True)

    async def launch(self, handle: str, now: datetime) -> bool:
        """Opens something that's on the screen: a file, a pull request."""
        target = self._opens.get(handle)
        return target is not None and await self._sources.open(target, now)

    def _handle(self, target: str) -> str:
        handle = hashlib.sha256(target.encode()).hexdigest()[:16]
        self._opens[handle] = target
        return handle

    # --- what it's about

    @staticmethod
    def _area(wanted: str) -> str | None:
        """An area or a whole kind of record, if that's all that was asked for."""
        words = _words(wanted)
        for name, means in _MEANS.items():
            if all(w in means.split() or w == name for w in words):
                return name
        if len(words) == 1:
            return next((k for k in record_repo.KINDS if words[0] in (k, k.removesuffix("s"))), None)
        return None

    def _choice(self) -> WorkshopView:
        with transaction(self._factory) as session:
            found = {k: record_repo.search(session, kind=k, query=None, limit=MOST_ROWS) for k in _CHOICES}
            empty = {a for a in _AREAS if a != "health" and not self._area_panels(session, a)}
        panels = [
            Panel(id=kind, title=title, look="tiles", rows=[_tile(r) for r in found[kind]])
            for kind, title in _CHOICES.items()
            if found[kind]
        ]
        areas = [
            WorkshopRow(label=title, value=says, topic=key) for key, (title, says) in _AREAS.items() if key not in empty
        ]
        return WorkshopView(
            topic=None, title="Workshop", panels=[Panel(id="areas", title="Areas", look="tiles", rows=areas), *panels]
        )

    def _look_up(self, wanted: str, area: str | None) -> _Topic | None:
        with transaction(self._factory) as session:
            if area is not None:
                return self._whole_area(session, area)
            kind, _, name = wanted.partition(":")
            if name and kind in record_repo.KINDS:
                records = record_repo.search(session, kind=kind, query=None, limit=record_repo.MAX_ROWS)
            else:
                name = wanted
                records = record_repo.search(session, kind=None, query=None, limit=record_repo.MAX_ROWS)
            named = [(self._fits(name, _name(r)), r) for r in records if r.kind not in record_repo.SINGLE]
            best, record = max(named, key=lambda n: n[0], default=(0.0, None))
            if record is None or best == 0:
                return None
            title = _name(record)
            words = _words(title)
            panels = [_facts(record, "overview", "Overview")]
            related = [
                _tile(r)
                for r in records
                if (r.kind, r.id) != (record.kind, record.id)
                and r.kind not in record_repo.SINGLE
                and all(w in " ".join(map(_said, r.fields.values())).casefold() for w in words)
            ]
            if related:
                panels.append(Panel(id="related", title="Connected", look="tiles", rows=related[:MOST_ROWS]))
            return _Topic(f"{record.kind}:{title}", title, words, panels, record)

    @staticmethod
    def _fits(wanted: str, name: str) -> float:
        """How well a record's name fits: the same, all of its words, or all of the wanted ones."""
        if wanted.casefold() == name.casefold():
            return 3
        asked, has = set(_words(wanted)), set(_words(name))
        if has <= asked:
            return 2 + len(has) / 100
        return 1 + len(asked) / len(has) if asked <= has else 0

    @staticmethod
    def _area_panels(session: Session, area: str) -> list[Panel]:
        panels = []
        for kind in _AREA_KINDS.get(area, (area,)):
            records = record_repo.search(session, kind=kind, query=None, limit=MOST_PANELS)
            if kind in record_repo.SINGLE:
                panels += [_facts(r, kind, kind.capitalize()) for r in records if r.fields]
            elif area in _AREA_KINDS:
                rows = [_tile(r) for r in records]
                panels += [Panel(id=kind, title=kind.capitalize(), look="tiles", rows=rows)] if rows else []
            else:
                panels += [_facts(r, f"{kind}:{r.id}", _name(r)) for r in records]
        return panels

    def _whole_area(self, session: Session, area: str) -> _Topic:
        title = _AREAS[area][0] if area in _AREAS else area.capitalize()
        panels = self._area_panels(session, area)
        if not panels:
            raise ToolFailure(f"There's nothing on record for {title.lower()} yet.")
        return _Topic(area, title, [], panels)

    # --- what there is about it

    async def _numbers(self, now: datetime) -> list[Panel]:
        found = await self._sources.stats.series(TREND_DAYS, now)
        return [_trend(s) for s in found if s.measure.area in (Area.SLEEP, Area.ACTIVITY, Area.BODY)]

    async def _at_hand(self, topic: _Topic, now: datetime) -> list[Panel]:
        found = await asyncio.gather(
            self._try(self._tasks(topic), SOURCE_S),
            self._try(self._memories(topic, now), SOURCE_S),
            self._try(self._reminders(topic), SOURCE_S),
        )
        jobs = [
            WorkshopRow(label=j.title, value=j.state, at=j.started_at)
            for j in self._sources.jobs()
            if self._about(topic, f"{j.title} {j.task}")
        ]
        panels = [p for p in found if p is not None]
        return [*panels, *([Panel(id="jobs", title="Jobs", look="list", rows=jobs[:MOST_ROWS])] if jobs else [])]

    @staticmethod
    def _about(topic: _Topic, text: str) -> bool:
        return bool(topic.words) and all(w in text.casefold() for w in topic.words)

    async def _memories(self, topic: _Topic, now: datetime) -> Panel | None:
        rows = [WorkshopRow(label=text, at=at) for text, at in await self._sources.recall(topic.title, now)]
        return Panel(id="memories", title="What I remember", look="list", rows=rows[:MOST_ROWS]) if rows else None

    async def _tasks(self, topic: _Topic) -> Panel | None:
        found = [t for t in await self._sources.tasks() if self._about(topic, f"{t.title} {t.project or ''}")]
        rows = [WorkshopRow(label=t.title, value="Important" if t.important else "", at=t.due_on) for t in found]
        return Panel(id="tasks", title="Tasks", look="list", rows=rows[:MOST_ROWS]) if rows else None

    async def _reminders(self, topic: _Topic) -> Panel | None:
        rows = [WorkshopRow(label=t, at=at) for t, at in await self._sources.reminders() if self._about(topic, t)]
        return Panel(id="reminders", title="Reminders", look="list", rows=rows[:MOST_ROWS]) if rows else None

    async def _calendar(self, topic: _Topic, now: datetime) -> Panel | None:
        found = await self._sources.events(now - BACK, now + AHEAD, " ".join(topic.words))
        rows = [WorkshopRow(label=e.title, value=e.location or "", at=e.start) for e in found if not e.declined]
        return Panel(id="calendar", title="Calendar", look="list", rows=rows[:MOST_ROWS]) if rows else None

    async def _github(self, topic: _Topic, now: datetime) -> Panel | None:
        rows = [
            WorkshopRow(
                label=p.title,
                value=p.status(),
                opens=self._handle(f"https://github.com/{p.repo}/pull/{p.number}"),
            )
            for p in await self._sources.prs()
            if self._about(topic, p.repo.replace("-", " ").replace("_", " ")) or self._about(topic, p.title)
        ]
        return Panel(id="github", title="GitHub", look="list", rows=rows[:MOST_ROWS]) if rows else None

    async def _files(self, topic: _Topic, now: datetime) -> Panel | None:
        found = rank(await self._sources.find(topic.words, now), topic.words)
        rows = [
            WorkshopRow(label=PureWindowsPath(p).name, value=str(PureWindowsPath(p).parent), opens=self._handle(p))
            for p in found[:MOST_ROWS]
        ]
        return Panel(id="files", title="On this PC", look="list", rows=rows) if rows else None

    async def _follow(self, topic: _Topic, view: WorkshopView, now: datetime) -> None:
        if not topic.words:
            return
        rest = [
            self._try(self._calendar(topic, now), SOURCE_S),
            self._try(self._github(topic, now), SOURCE_S),
            self._try(self._files(topic, now), FILES_S),
        ]
        for coming in asyncio.as_completed(rest):
            if panel := await coming:
                self.show(view.model_copy(update={"panels": [panel], "more": True}))

    @staticmethod
    async def _try(source: Awaitable[Panel | None], limit_s: float) -> Panel | None:
        try:
            return await asyncio.wait_for(source, limit_s)
        except ToolFailure:
            return None
        except Exception as err:  # one source less; type only, errors can carry text
            logger.warning("the workshop goes without a source (%s)", type(err).__name__)
            return None


def workshop_tool(workshop: Workshop) -> ToolSpec:
    async def handler(args: dict[str, Any], ctx: ToolContext) -> str:
        if args.get("close"):
            workshop.close()
            return "It's put away."
        view = await workshop.open(args.get("topic"), ctx.now)
        names = ", ".join(p.title for p in view.panels)
        return f"{view.title} is spread out on the screens: {names}. More may follow. One short line is enough."

    return ToolSpec(
        name="workshop",
        group=GROUP,
        description=(
            "Spread out everything about one thing over the screens as holograms Zach can grab and move: a project, "
            "person, goal, place, a kind of record (goals, routines, skills), or an area (health, wardrobe, home, "
            "profile). For 'pull up everything on X', 'show me X' when X is more than a fact, or 'open the workshop'. "
            "No topic shows what there is to choose from. `close` puts it away."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "topic": {"type": "string", "maxLength": MAX_TOPIC, "description": "Its name, like Kite or health"},
                "close": {"type": "boolean"},
            },
        },
        handler=handler,
        outside=False,
        activity="Spreading it out",
    )
