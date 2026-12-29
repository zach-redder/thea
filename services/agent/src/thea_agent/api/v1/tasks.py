"""Zach's task list. Design: docs/focus.md."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import (
    TaskCreateRequest,
    TaskItem,
    TaskListRequest,
    TaskListResponse,
    TaskSettleRequest,
    TaskUpdateRequest,
)
from thea_agent.core.services import Services
from thea_agent.focus.tasks import NotYet, Task, TaskError, UnknownTask
from thea_agent.stats.habits import utc_now

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _item(task: Task) -> TaskItem:
    return TaskItem.model_validate(task, from_attributes=True)


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except UnknownTask as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from err
    except NotYet as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err
    except TaskError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err)) from err


@router.post("/list")
async def list_tasks(request: TaskListRequest, services: Services) -> TaskListResponse:
    now, words = utc_now(), (request.search or "").casefold()
    today, *found = await asyncio.gather(
        services.tasks.today(now),
        services.tasks.open(now),
        services.tasks.resting(now),
        services.tasks.done_today(now),
    )
    items, resting, done = (
        [_item(t) for t in tasks if words in f"{t.title} {t.project or ''}".casefold()] for tasks in found
    )
    return TaskListResponse(today=today, items=items, resting=resting, done=done)


@router.post("/create")
async def create_task(request: TaskCreateRequest, services: Services) -> TaskItem:
    with _errors():
        return _item(await services.tasks.add(now=utc_now(), **request.model_dump()))


@router.post("/update")
async def update_task(request: TaskUpdateRequest, services: Services) -> TaskItem:
    with _errors():
        values = request.model_dump(exclude_unset=True, exclude={"id"})
        return _item(await services.tasks.change(request.id, utc_now(), **values))


@router.post("/settle")
async def settle_task(request: TaskSettleRequest, services: Services) -> TaskItem:
    """Check it off, put it back, or take it off the list. A daily one comes back on its next day."""
    with _errors():
        return _item(await services.tasks.settle(request.id, request.state, utc_now()))
