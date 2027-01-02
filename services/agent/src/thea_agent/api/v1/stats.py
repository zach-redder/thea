"""Read-only life stats for the dashboard, plus habit check-offs. Design: docs/stats-and-dashboard.md."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import (
    AgendaEntry,
    AgendaResponse,
    HabitArchiveResponse,
    HabitCreateRequest,
    HabitDay,
    HabitItem,
    HabitListResponse,
    HabitLogRequest,
    LifeDay,
    LifeListResponse,
    LifeMoment,
    LifeNumber,
    ListRequest,
    MachineResponse,
    MetricLogRequest,
    MetricLogResponse,
    ProjectsResponse,
    ProjectTile,
    ReminderDone,
    ReminderItem,
    StatPoint,
    StatSeries,
    StatsSeriesResponse,
    StatsSummaryResponse,
    TaskItem,
    TodayResponse,
)
from thea_agent.core.machine import read_machine
from thea_agent.core.services import Services
from thea_agent.stats.habits import Habit, HabitError, UnknownHabit, utc_now, zone
from thea_agent.stats.numbers import BY_KEY, Area, Sample, Series
from thea_agent.tools.registry import ToolFailure
from thea_db.db import transaction
from thea_db.repositories import life_repo

router = APIRouter(tags=["stats"])


def _habit(h: Habit) -> HabitItem:
    s = h.stats
    return HabitItem(
        id=h.id,
        name=h.name,
        category=h.category,
        frequency=h.frequency,
        due=s.due,
        today=s.today,
        streak=s.streak,
        best=s.best,
        streak_unit=s.unit,
        done_30=s.done_30,
        recent=[HabitDay(day=d.day, status=d.status, due=d.due) for d in s.recent],
    )


@contextmanager
def _habit_errors() -> Iterator[None]:
    try:
        yield
    except UnknownHabit as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from err
    except HabitError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err)) from err


@router.get("/today")
async def today(services: Services) -> TodayResponse:
    """Agenda, habits due, and what's new on connected accounts."""
    view = await services.today.read(utc_now())
    return TodayResponse(
        date=view.date,
        timezone=view.timezone,
        agenda=AgendaResponse(
            state=view.agenda.state,
            items=[
                AgendaEntry(title=i.title, start=i.start, end=i.end, all_day=i.all_day, location=i.location)
                for i in view.agenda.items
            ],
        ),
        habits=[_habit(h) for h in view.habits],
        news=view.news,
        reminders=[ReminderItem(id=r.id, text=r.text, due_at=r.due_at) for r in view.reminders],
        tasks=[TaskItem.model_validate(t, from_attributes=True) for t in view.tasks],
    )


@router.post("/reminders/done")
async def reminder_done(id: int, services: Services) -> ReminderDone:
    """Tick off a reminder or cancel a timer. False if it wasn't open."""
    return ReminderDone(done=await services.reminders.clear(id, utc_now()))


@router.get("/machine")
async def machine() -> MachineResponse:
    """How the computer she runs on is doing. Takes a second."""
    return MachineResponse.model_validate(await asyncio.to_thread(read_machine), from_attributes=True)


@router.get("/projects")
async def projects(services: Services) -> ProjectsResponse:
    """How each Vercel, Supabase and Render project was doing at the last sync (every 15 minutes)."""
    tiles = await services.awareness.tiles(["vercel", "supabase", "render"])
    return ProjectsResponse(items=[ProjectTile.model_validate(t) for t in tiles])


Range = Literal["7d", "30d", "90d", "365d"]


def _series(s: Series) -> StatSeries:
    m = s.measure
    return StatSeries(
        area=m.area.value,
        name=m.name,
        label=m.label,
        unit=m.unit,
        how=m.how,
        value=s.value,
        previous=s.previous,
        points=[StatPoint(day=d, value=v) for d, v in s.points],
    )


@router.get("/stats/summary")
async def stats_summary(services: Services, range: Range = "7d") -> StatsSummaryResponse:
    """Every measure that has data in the range."""
    days = int(range[:-1])
    found = await services.stats.series(days, utc_now())
    return StatsSummaryResponse(range_days=days, items=[_series(s) for s in found])


@router.get("/stats/series")
async def stats_series(services: Services, area: Area, range: Range = "30d") -> StatsSeriesResponse:
    """One area, day by day."""
    days = int(range[:-1])
    found = await services.stats.series(days, utc_now(), area)
    return StatsSeriesResponse(area=area.value, range_days=days, series=[_series(s) for s in found])


@router.post("/metrics/log")
async def log_metrics(request: MetricLogRequest, services: Services) -> MetricLogResponse:
    """Health numbers from the phone, one per day; sending a day again replaces it."""
    samples = [Sample(s.area, s.name, s.value, s.day) for s in request.samples]
    try:
        return MetricLogResponse(saved=await services.stats.log(samples, utc_now()))
    except ToolFailure as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err)) from err


@router.post("/habits/list")
async def list_habits(request: ListRequest, services: Services) -> HabitListResponse:
    found = await services.habits.all(utc_now())
    if request.search:
        found = [h for h in found if request.search.lower() in h.name.lower()]
    page = found[request.offset : request.offset + request.limit]
    return HabitListResponse(
        items=[_habit(h) for h in page],
        total=len(found),
        offset=request.offset,
        limit=request.limit,
        has_more=request.offset + len(page) < len(found),
    )


@router.post("/habits/create")
async def create_habit(request: HabitCreateRequest, services: Services) -> HabitItem:
    """Start a habit. One archived under the same name comes back with its history."""
    with _habit_errors():
        return _habit(await services.habits.add(request.name, request.frequency, utc_now(), category=request.category))


@router.post("/habits/log")
async def log_habit(request: HabitLogRequest, services: Services) -> HabitItem:
    logged = None if request.status == "clear" else request.status
    with _habit_errors():
        return _habit(
            await services.habits.log(request.habit_id, logged, utc_now(), day=request.day, notes=request.notes)
        )


@router.post("/habits/archive")
async def archive_habit(id: int, services: Services) -> HabitArchiveResponse:
    """Stop tracking it. The history stays."""
    with _habit_errors():
        await services.habits.archive(id, utc_now())
    return HabitArchiveResponse(archived=True)


def _moment(m: life_repo.Moment) -> LifeMoment:
    """A memory goes by where it came from: 'integration:github' -> github, 'phone:share' -> phone."""
    kind, (origin, _, rest) = m.kind, (m.source or "").partition(":")
    if kind == "memory" and origin in ("integration", "phone"):
        kind = rest if origin == "integration" else origin
    conversation = int(rest) if origin == "conversation" and rest.isdigit() else None
    return LifeMoment(kind=kind, text=m.text, at=m.at, minutes=m.minutes, conversation_id=conversation)


@router.post("/life/list")
async def list_life_log(request: ListRequest, services: Services) -> LifeListResponse:
    """The documentation of life: what he did, day by day."""

    def query() -> LifeListResponse:
        with transaction(services.session_factory) as session:
            days, total = life_repo.days(
                session, tz=zone(session), offset=request.offset, limit=request.limit, search=request.search
            )
        return LifeListResponse(
            items=[
                LifeDay(
                    day=d.day,
                    moments=[_moment(m) for m in d.moments],
                    numbers=[
                        LifeNumber(name=m.name, label=m.label, unit=m.unit, value=value)
                        for m, value in ((BY_KEY[key], value) for key, value in d.numbers.items())
                    ],
                )
                for d in days
            ],
            total=total,
            offset=request.offset,
            limit=request.limit,
            has_more=request.offset + len(days) < total,
        )

    return await asyncio.to_thread(query)
