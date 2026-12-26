"""Her background jobs and the workshop, for the screens' own buttons (ADR 0030)."""

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import JobList, WorkshopLaunch, WorkshopOpen
from thea_agent.channels.live import JobView
from thea_agent.core.services import Services, job_view
from thea_agent.runtime.workshop import WorkshopView
from thea_agent.stats.habits import utc_now
from thea_agent.tools.registry import ToolFailure

router = APIRouter(tags=["workbench"])


@router.get("/jobs")
async def list_jobs(services: Services) -> JobList:
    await services.jobs.load()
    return JobList(items=[job_view(j) for j in services.jobs.all])


@router.post("/jobs/stop")
async def stop_job(id: str, services: Services) -> JobView:
    """It can go on later from where it was."""
    try:
        job = services.jobs.find(id)
        await services.jobs.pause(job)
    except ToolFailure as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from err
    return job_view(job)


@router.post("/jobs/continue")
async def continue_job(id: str, services: Services) -> JobView:
    try:
        job = services.jobs.find(id)
        await services.jobs.go_on(job)
    except ToolFailure as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err
    return job_view(job)


@router.post("/workshop/open")
async def open_workshop(request: WorkshopOpen, services: Services) -> WorkshopView:
    """Also shown on the hologram; what takes longer follows there."""
    try:
        return await services.workshop.open(request.topic, utc_now())
    except ToolFailure as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from err


@router.post("/workshop/launch")
async def launch(request: WorkshopLaunch, services: Services) -> dict[str, bool]:
    """Opens a file or page that the workshop shows. Anything else is refused."""
    if not await services.workshop.launch(request.opens, utc_now()):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That couldn't be opened on the PC.")
    return {"opened": True}
