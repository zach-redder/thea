"""Read-only life stats for the dashboard, plus habit check-offs. Design: docs/stats-and-dashboard.md."""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1._not_implemented import not_implemented
from thea_agent.api.v1.schemas import (
    AgendaEntry,
    AgendaResponse,
    HabitArchiveResponse,
    HabitCreateRequest,
    HabitDay,
    HabitItem,
    HabitListResponse,
    HabitLogRequest,
    ListRequest,
    TodayResponse,
)
from thea_agent.core.services import Services
from thea_agent.stats.habits import Habit, HabitError, UnknownHabit, utc_now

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
    )


@router.get("/stats/summary")
async def stats_summary(range: str = "7d") -> None:
    not_implemented("stats summary")


@router.get("/stats/series")
async def stats_series(area: str, range: str = "30d") -> None:
    """Time series for one area (sleep, steps, commits, ...) for a chart."""
    not_implemented("stats series")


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


@router.post("/life/list")
async def list_life_log(request: ListRequest) -> None:
    """The documentation of life: a searchable timeline of events and memories."""
    not_implemented("life log")
