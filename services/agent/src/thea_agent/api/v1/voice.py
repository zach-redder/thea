"""Push-to-talk: a recording in, the words out. The recording is passed on in memory and never kept."""

from fastapi import APIRouter, HTTPException, Request, status

from thea_agent.api.v1.schemas import TranscribeResponse
from thea_agent.channels.voice import VoiceUnavailable
from thea_agent.core.services import Services
from thea_contracts import MAX_RECORDING_BYTES

router = APIRouter(prefix="/voice", tags=["voice"])


@router.post("/transcribe")
async def transcribe(request: Request, services: Services) -> TranscribeResponse:
    """The body is the recording itself (WebM or MP4). `text` is empty when nobody spoke."""
    audio = bytearray()
    async for chunk in request.stream():
        audio += chunk
        if len(audio) > MAX_RECORDING_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "That recording is too long.")
    if not audio:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That recording is empty.")
    try:
        return TranscribeResponse(text=await services.voice.transcribe(bytes(audio)))
    except VoiceUnavailable as err:
        raise HTTPException(err.status if err.status in (413, 422) else 503, str(err)) from err
