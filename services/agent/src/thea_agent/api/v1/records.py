"""What's on record about Zach, to fill in and correct on the dashboard."""

import asyncio
from collections.abc import Callable

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.orm import Session

from thea_agent.api.v1.schemas import (
    DeleteRecord,
    RecordField,
    RecordGroup,
    RecordGroups,
    RecordItem,
    RecordValue,
    SavedRecord,
    SaveRecord,
)
from thea_agent.channels.live import LiveChanged
from thea_agent.core.services import Services
from thea_agent.stats.records import GROUP
from thea_db.db import transaction
from thea_db.repositories import record_repo

router = APIRouter(prefix="/records", tags=["records"])


async def _run[T](services: Services, work: Callable[[Session], T]) -> T:
    def run() -> T:
        with transaction(services.session_factory) as session:
            return work(session)

    try:
        return await asyncio.to_thread(run)
    except record_repo.BadRecord as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err


def _group(session: Session, kind: str) -> RecordGroup:
    found = record_repo.search(session, kind=kind, query=None, limit=record_repo.MAX_ROWS)
    return RecordGroup(
        kind=kind,
        single=kind in record_repo.SINGLE,
        fields=[RecordField(name=f, type=record_repo.type_of(kind, f)) for f in record_repo.fields_of(kind)],
        items=[RecordItem(id=r.id, values=[RecordValue(name=n, value=v) for n, v in r.fields.items()]) for r in found],
    )


@router.post("/list")
async def list_records(services: Services) -> RecordGroups:
    """Everything, by kind: it's one person's life, so there's no paging (the repository caps each kind)."""
    return await _run(services, lambda s: RecordGroups(groups=[_group(s, kind) for kind in record_repo.KINDS]))


@router.post("/save")
async def save_record(request: SaveRecord, services: Services) -> SavedRecord:
    """Adds one, or changes the given fields of an existing one."""
    saved = await _run(services, lambda s: record_repo.save(s, request.kind, request.id, request.fields))
    services.live.publish(LiveChanged(area=GROUP))
    return SavedRecord(id=saved)


@router.post("/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete_record(request: DeleteRecord, services: Services) -> None:
    await _run(services, lambda s: record_repo.remove(s, request.kind, request.id))
    services.live.publish(LiveChanged(area=GROUP))
