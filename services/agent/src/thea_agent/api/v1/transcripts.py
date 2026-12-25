"""Written transcripts of the room: start, stop, and the saved files."""

import asyncio

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import SavedTranscript, TranscriptItem, TranscriptState, TranscriptText
from thea_agent.channels.live import LiveChanged
from thea_agent.core.services import Services
from thea_agent.stats.habits import utc_now
from thea_agent.tools.registry import ToolFailure
from thea_contracts import TranscriptLine

router = APIRouter(prefix="/transcripts", tags=["transcripts"])


@router.get("")
async def transcripts(services: Services) -> TranscriptState:
    started = await services.transcripts.started()
    files = await asyncio.to_thread(services.transcripts.files)
    return TranscriptState(
        running=started is not None,
        started_at=started,
        items=[TranscriptItem(name=f.name, saved_at=f.saved_at) for f in files],
    )


@router.post("/start")
async def start(services: Services) -> TranscriptState:
    try:
        await services.transcripts.start(utc_now())
    except ToolFailure as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err
    services.live.publish(LiveChanged(area="transcripts"))
    return await transcripts(services)


@router.post("/stop")
async def stop(services: Services) -> SavedTranscript:
    """Takes as long as the summary does. `name` is null when nobody said anything."""
    try:
        saved = await services.transcripts.stop()
    except ToolFailure as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err
    services.live.publish(LiveChanged(area="transcripts"))
    return SavedTranscript(name=saved.name, summary=saved.summary)


@router.post("/lines", status_code=status.HTTP_202_ACCEPTED)
async def add_line(line: TranscriptLine, services: Services) -> None:
    """From the voice service, a sentence at a time. Ignored unless a transcript is running."""
    await services.transcripts.add(line.text, line.at, line.source)


@router.get("/text")
async def text(name: str, services: Services) -> TranscriptText:
    found = await asyncio.to_thread(services.transcripts.read, name)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such transcript")
    return TranscriptText(name=name, text=found)
