"""Her mode, how he wants her to be and how much she asks, phrases, the morning brief, turn timings."""

import asyncio
import logging
from datetime import time

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import (
    AskSwitch,
    BriefTime,
    DeleteResponse,
    ModeState,
    ModeSwitch,
    NewPhrase,
    NewPreference,
    PhraseItem,
    PhraseList,
    PreferenceItem,
    PreferenceList,
    RemarkSwitch,
    TimingList,
)
from thea_agent.channels.voice import VoiceUnavailable
from thea_agent.core.services import Services
from thea_agent.runtime import preferences
from thea_agent.stats.habits import utc_now
from thea_agent.tools.registry import PC_GROUP, is_relaxed
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo, phrase_repo, prompts_repo, tool_repo

logger = logging.getLogger(__name__)
router = APIRouter(tags=["modes"])
BY = "dashboard"


@router.get("/mode")
async def get_mode(services: Services) -> ModeState:
    recording = await services.transcripts.started() is not None

    def read() -> ModeState:
        with transaction(services.session_factory) as session:
            config = config_repo.get_config(session)
            mode = config.mode if config else mode_repo.ACTIVE
            return ModeState.model_validate({"mode": mode, "since": mode_repo.since(session), "recording": recording})

    return await asyncio.to_thread(read)


@router.post("/mode")
async def set_mode(request: ModeSwitch, services: Services) -> ModeState:
    def save() -> bool:
        with transaction(services.session_factory) as session:
            return mode_repo.switch(session, request.mode, at=utc_now(), by=BY)

    changed = await asyncio.to_thread(save)
    if changed or request.mode == mode_repo.OFF:  # off again: maybe the first time didn't stop everything
        await services.runner.switched(request.mode, BY)
        if request.mode in (mode_repo.ASLEEP, mode_repo.OFF):
            for answering in (services.answering, services.answering_guest):
                if answering is not None:
                    answering.task.cancel()
            try:
                await services.voice.hush()
            except VoiceUnavailable as err:  # then nobody is talking there either
                logger.info("couldn't silence the room: %s", err)
    return await get_mode(services)


@router.get("/brief")
async def get_brief(services: Services) -> BriefTime:
    at = await services.brief.at()
    return BriefTime(at=f"{at:%H:%M}" if at else None)


@router.post("/brief")
async def set_brief(request: BriefTime, services: Services) -> BriefTime:
    await services.brief.set(time.fromisoformat(request.at) if request.at else None)
    return request


@router.get("/remarks")
async def get_remarks(services: Services) -> RemarkSwitch:
    def read() -> bool:
        with transaction(services.session_factory) as session:
            config = config_repo.get_config(session)
            return config is None or config.comments_unasked

    return RemarkSwitch(on=await asyncio.to_thread(read))


@router.post("/remarks")
async def set_remarks(request: RemarkSwitch, services: Services) -> RemarkSwitch:
    def save() -> None:
        with transaction(services.session_factory) as session:
            config_repo.set_comments_unasked(session, request.on)

    await asyncio.to_thread(save)
    if not request.on:
        services.companion.forget()
    return request


@router.get("/permissions")
async def get_permissions(services: Services) -> AskSwitch:
    def read() -> bool:
        with transaction(services.session_factory) as session:
            return is_relaxed(tool_repo.tool_groups(session))

    return AskSwitch(relaxed=await asyncio.to_thread(read))


@router.post("/permissions")
async def set_permissions(request: AskSwitch, services: Services) -> AskSwitch:
    def save() -> None:
        with transaction(services.session_factory) as session:
            tool_repo.set_requires_confirm(session, PC_GROUP, not request.relaxed)

    await asyncio.to_thread(save)
    return await get_permissions(services)


@router.get("/phrases")
async def list_phrases(services: Services) -> PhraseList:
    def read() -> PhraseList:
        with transaction(services.session_factory) as session:
            return PhraseList(items=[PhraseItem(**vars(p)) for p in phrase_repo.all_phrases(session)])

    return await asyncio.to_thread(read)


@router.post("/phrases")
async def add_phrase(request: NewPhrase, services: Services) -> PhraseItem:
    """The same words again replace what they meant."""

    def save() -> PhraseItem:
        with transaction(services.session_factory) as session:
            new = phrase_repo.add(session, request.phrase, request.request, at=utc_now(), on_button=request.on_button)
            return PhraseItem(**vars(new))

    try:
        return await asyncio.to_thread(save)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err


@router.post("/phrases/delete")
async def delete_phrase(id: int, services: Services) -> DeleteResponse:
    def run() -> bool:
        with transaction(services.session_factory) as session:
            return phrase_repo.remove(session, id)

    if not await asyncio.to_thread(run):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such phrase")
    return DeleteResponse(deleted=True)


@router.get("/preferences")
async def list_preferences(services: Services) -> PreferenceList:
    """How he wants her to be, in the order he asked."""

    def read() -> PreferenceList:
        with transaction(services.session_factory) as session:
            kept = prompts_repo.preferences(session)
        return PreferenceList(items=[PreferenceItem(id=p.id, text=p.prompt) for p in kept])

    return await asyncio.to_thread(read)


@router.post("/preferences")
async def add_preference(request: NewPreference, services: Services) -> PreferenceItem:
    def save() -> PreferenceItem:
        with transaction(services.session_factory) as session:
            new = preferences.keep(session, request.text, at=utc_now())
            return PreferenceItem(id=new.id, text=new.prompt)

    try:
        return await asyncio.to_thread(save)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err


@router.post("/preferences/delete")
async def delete_preference(id: int, services: Services) -> DeleteResponse:
    def run() -> bool:
        with transaction(services.session_factory) as session:
            return prompts_repo.remove_preference(session, id)

    if not await asyncio.to_thread(run):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such preference")
    return DeleteResponse(deleted=True)


@router.get("/timings")
async def timings(services: Services) -> TimingList:
    """The last turns, newest first: when each stage was reached, and how long each tool took."""
    return TimingList.model_validate({"items": await services.timings.recent()})
