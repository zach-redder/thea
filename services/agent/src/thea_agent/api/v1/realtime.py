"""WebSocket for live clients: streamed replies now; push-to-talk audio, approvals and proactive pushes later.

Protocol: client sends {"type": "auth", "token"} first, the server answers {"type": "ready"}; then
{"type": "chat", "message", "session_id"?, "channel"?} frames get the same events as /chat/stream
(session, delta..., done | error).

Browsers can't set an Authorization header on a WebSocket, so the token travels
as the first message: {"type": "auth", "token": "..."}. Nothing else is read or
sent until that check passes.
"""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status
from pydantic import ValidationError

from thea_agent.api.v1.schemas import ChatRequest, StreamError
from thea_agent.api.v1.timed import timed
from thea_agent.api.v1.turns import stream_turn
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.security import configured_token
from thea_agent.core.services import AppServices
from thea_contracts.auth import token_matches

router = APIRouter(tags=["realtime"])
AUTH_TIMEOUT_SECONDS = 5.0


async def authenticated(websocket: WebSocket, expected: str | None) -> bool:
    try:
        first = await asyncio.wait_for(websocket.receive_json(), timeout=AUTH_TIMEOUT_SECONDS)
    except (TimeoutError, ValueError, WebSocketDisconnect):
        return False
    token = first.get("token") if isinstance(first, dict) and first.get("type") == "auth" else None
    return token_matches(token if isinstance(token, str) else None, expected)


@router.websocket("/ws")
async def realtime(websocket: WebSocket, settings: Annotated[Settings, Depends(get_settings)]) -> None:
    await websocket.accept()
    if not await authenticated(websocket, configured_token(settings)):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    services: AppServices | None = getattr(websocket.app.state, "services", None)
    if services is None:
        await websocket.send_json(StreamError(detail="THEA is still starting up").model_dump(mode="json"))
        await websocket.close(code=status.WS_1011_INTERNAL_ERROR)
        return

    await websocket.send_json({"type": "ready"})
    try:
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
    except WebSocketDisconnect:
        return
