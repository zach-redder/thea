"""The dashboard's memory browser: see what she remembers and why, add to it, correct it, forget or delete it."""

import asyncio
import re

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import DeleteResponse, MemoryDraft, MemoryItem, MemoryListRequest, MemoryListResponse
from thea_agent.core.services import AppServices, Services
from thea_agent.memory.operations import MemoryOp
from thea_agent.memory.tools import write
from thea_agent.stats.habits import utc_now
from thea_db.db import transaction
from thea_db.repositories import entity_repo, memory_repo
from thea_db.repositories.memory_repo import MemoryRow

router = APIRouter(tags=["memory"])

_CONVERSATION_SOURCE = re.compile(r"^conversation:(\d+)$")


def _item(row: MemoryRow, names: dict[tuple[str, int], str]) -> MemoryItem:
    match = _CONVERSATION_SOURCE.match(row.source or "")
    ref = (row.related_table, row.related_id) if row.related_table and row.related_id is not None else None
    return MemoryItem(
        id=row.id,
        content=row.content,
        occurred_at=row.occurred_at,
        created_at=row.created_at,
        last_recalled_at=row.last_recalled_at,
        salience=row.salience,
        status=row.status,
        superseded_by=row.superseded_by,
        source=row.source,
        conversation_id=int(match.group(1)) if match else None,
        related_table=row.related_table,
        related_id=row.related_id,
        related_name=names.get(ref) if ref else None,
    )


@router.post("/memories/list")
async def list_memories(request: MemoryListRequest, services: Services) -> MemoryListResponse:
    def query() -> MemoryListResponse:
        with transaction(services.session_factory) as session:
            rows, total = memory_repo.list_memories(
                session,
                status=request.status,
                offset=request.offset,
                limit=request.limit,
                search=request.search,
                by_weight=request.order == "weight",
            )
            names = {(e.table, e.id): e.name for e in entity_repo.directory(session)}
        return MemoryListResponse(
            items=[_item(r, names) for r in rows],
            total=total,
            offset=request.offset,
            limit=request.limit,
            has_more=request.offset + len(rows) < total,
        )

    return await asyncio.to_thread(query)


async def _apply(services: AppServices, op: MemoryOp) -> MemoryItem | None:
    """By his own hand, so private mode doesn't stop it."""
    report = await write(
        services.session_factory, services.writer, [op], source="dashboard", now=utc_now(), even_private=True
    )
    if report is None or not (kept := [*report.inserted, *report.merged]):
        return None

    def read() -> MemoryItem | None:
        with transaction(services.session_factory) as session:
            row = memory_repo.get_memory(session, kept[0])
            names = {(e.table, e.id): e.name for e in entity_repo.directory(session)}
        return _item(row, names) if row else None

    return await asyncio.to_thread(read)


@router.post("/memories")
async def add_memory(draft: MemoryDraft, services: Services) -> MemoryItem:
    """Something she already knows is returned as it was, not kept twice."""
    item = await _apply(services, MemoryOp(op="remember", content=draft.content, salience=draft.salience))
    if item is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "There's nothing in that to remember.")
    return item


@router.post("/memories/update")
async def update_memory(id: int, draft: MemoryDraft, services: Services) -> MemoryItem:
    """A correction: a new memory takes over and the old wording stays as its history."""
    op = MemoryOp(op="update_fact", memory_id=id, content=draft.content, salience=draft.salience)
    item = await _apply(services, op)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such memory")
    return item


@router.post("/memories/forget")
async def forget_memory(id: int, services: Services) -> MemoryItem:
    """Stop using it. The row stays (status forgotten, vector cleared) so the log still explains itself."""

    def run() -> MemoryItem | None:
        with transaction(services.session_factory) as session:
            if not memory_repo.forget(session, id):
                return None
            row = memory_repo.get_memory(session, id)
            names = {(e.table, e.id): e.name for e in entity_repo.directory(session)}
        return _item(row, names) if row else None

    item = await asyncio.to_thread(run)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such memory")
    return item


@router.post("/memories/delete")
async def delete_memory(id: int, services: Services) -> DeleteResponse:
    """Erase it entirely."""

    def run() -> bool:
        with transaction(services.session_factory) as session:
            return memory_repo.delete(session, id)

    if not await asyncio.to_thread(run):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such memory")
    return DeleteResponse(deleted=True)
