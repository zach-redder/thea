"""WebSocket for the desktop app: the agent asks, the app confirms and does (thea_contracts/desktop.py).

Same handshake as /ws: {"type": "auth", "token"} first, then {"type": "ready"}. The app then says hello
with what it allows, gets {"type": "attached"}, and the desktop tools exist until the socket closes.
"""

from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status
from pydantic import TypeAdapter, ValidationError

from thea_agent.api.v1.realtime import authenticated
from thea_agent.api.v1.room_turns import ask_aloud
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.security import configured_token
from thea_agent.core.services import AppServices
from thea_contracts import (
    DesktopAsking,
    DesktopFocus,
    DesktopHello,
    DesktopReport,
    DesktopResult,
    FromDesktop,
    ToDesktop,
)

router = APIRouter(tags=["desktop"])
_messages: TypeAdapter[DesktopHello | DesktopAsking | DesktopResult | DesktopReport | DesktopFocus] = TypeAdapter(
    FromDesktop
)


class _App:
    def __init__(self, websocket: WebSocket) -> None:
        self._websocket = websocket

    async def send(self, message: ToDesktop) -> None:
        await self._websocket.send_json(message.model_dump(mode="json"))


@router.websocket("/desktop")
async def desktop(websocket: WebSocket, settings: Annotated[Settings, Depends(get_settings)]) -> None:
    await websocket.accept()
    if not await authenticated(websocket, configured_token(settings)):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    services: AppServices | None = getattr(websocket.app.state, "services", None)
    if services is None:
        await websocket.close(code=status.WS_1011_INTERNAL_ERROR)
        return
    link, app = services.desktop, _App(websocket)
    link.on_asking = partial(ask_aloud, services)
    await websocket.send_json({"type": "ready"})
    try:
        while True:
            try:
                message = _messages.validate_json(await websocket.receive_text())
            except ValidationError:
                continue
            if isinstance(message, DesktopHello):  # again whenever Zach flips the switch in the tray
                link.attach(app, message)
                await websocket.send_json({"type": "attached"})
                if not message.actions:  # switched off: whatever was in front is none of her business now
                    services.companion.forget()
                    services.offers.forget()
                    services.focus.app_in_front("", "")
            elif isinstance(message, DesktopAsking):
                link.asking(app, message)
            elif isinstance(message, DesktopResult):
                link.receive(app, message)
            elif isinstance(message, DesktopFocus):
                if link.sees(app):
                    services.companion.noticed(message.app, message.title, message.game)
                    services.offers.noticed(message.app, message.title, message.game)
                    services.focus.app_in_front(message.app, message.title, message.game)
            else:
                await link.report(app, message)
    except WebSocketDisconnect:
        return
    finally:
        if link.sees(app):
            services.companion.forget()
            services.offers.forget()
            services.focus.app_in_front("", "")
        link.detach(app)
