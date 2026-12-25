"""WebSocket for live clients: what's going on in the house as it happens, and streamed replies.

Protocol: client sends {"type": "auth", "token"} first, the server answers {"type": "ready"}; then
{"type": "chat", "message", "session_id"?, "channel"?} frames get the same events as /chat/stream
(session, delta..., done | error). Between them come {"type": "live", "event": {...}} frames: what a room is
doing, what was asked there and how she answers, and what she says unasked (channels/live.py).

Browsers can't set an Authorization header on a WebSocket, so the token travels
as the first message: {"type": "auth", "token": "...", "hologram"?: true}. Nothing else is read or
sent until that check passes.
"""

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, ValidationError

from thea_agent.api.v1.schemas import ChatRequest, StreamError
from thea_agent.api.v1.timed import timed
from thea_agent.api.v1.turns import stream_turn
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.security import configured_token
from thea_agent.core.services import AppServices
from thea_contracts.auth import token_matches

router = APIRouter(tags=["realtime"])
AUTH_TIMEOUT_SECONDS = 5.0


async def authenticated(websocket: WebSocket, expected: str | None) -> dict[str, Any] | None:
    """Its first message, once the token in it is right."""
    try:
        first = await asyncio.wait_for(websocket.receive_json(), timeout=AUTH_TIMEOUT_SECONDS)
    except (TimeoutError, ValueError, WebSocketDisconnect):
        return None
    if not isinstance(first, dict) or first.get("type") != "auth":
        return None
    token = first.get("token")
    return first if token_matches(token if isinstance(token, str) else None, expected) else None


@router.websocket("/ws")
async def realtime(websocket: WebSocket, settings: Annotated[Settings, Depends(get_settings)]) -> None:
    await websocket.accept()
    hello = await authenticated(websocket, configured_token(settings))
    if hello is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    services: AppServices | None = getattr(websocket.app.state, "services", None)
    if services is None:
        await websocket.send_json(StreamError(detail="THEA is still starting up").model_dump(mode="json"))
        await websocket.close(code=status.WS_1011_INTERNAL_ERROR)
        return

    with services.live.watch(hologram=hello.get("hologram") is True) as screen:
        await websocket.send_json({"type": "ready"})
        showing = asyncio.create_task(_show(websocket, screen))
        try:
            await _converse(websocket, services)
        except WebSocketDisconnect:
            return
        finally:
            showing.cancel()


async def _show(websocket: WebSocket, screen: "asyncio.Queue[BaseModel | None]") -> None:
    try:
        while (event := await screen.get()) is not None:
            await websocket.send_json({"type": "live", "event": event.model_dump(mode="json")})
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
    except (WebSocketDisconnect, RuntimeError):  # it closed while this was being sent
        return


async def _converse(websocket: WebSocket, services: AppServices) -> None:
    while True:
        frame = await websocket.receive_json()
        if not (isinstance(frame, dict) and frame.get("type") == "chat"):
            await websocket.send_json(StreamError(detail="unsupported frame").model_dump(mode="json"))
            continue
        try:
            request = ChatRequest.model_validate({k: v for k, v in frame.items() if k != "type"})
        except ValidationError:
            await websocket.send_json(StreamError(detail="invalid chat frame").model_dump(mode="json"))
            continue
        # Turns run one at a time per socket, which keeps roles strictly alternating.
        async for event in timed(stream_turn(services.runner, request), services.timings, request.channel):
            await websocket.send_json(event.model_dump(mode="json"))
