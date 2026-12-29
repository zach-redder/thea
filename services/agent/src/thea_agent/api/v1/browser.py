"""WebSocket for the browser extension (thea_contracts/browser.py). Same handshake as /ws and /desktop."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status
from pydantic import TypeAdapter, ValidationError

from thea_agent.api.v1.realtime import authenticated
from thea_agent.core.config import Settings, get_settings
from thea_agent.core.security import configured_token
from thea_agent.core.services import AppServices
from thea_agent.focus.session import Locked
from thea_contracts import BrowserDone, BrowserEnd, BrowserFine, BrowserPage, BrowserText, FromBrowser, ToBrowser

router = APIRouter(tags=["focus"])
_messages: TypeAdapter[BrowserPage | BrowserFine | BrowserDone | BrowserEnd | BrowserText] = TypeAdapter(FromBrowser)


class _Browser:
    def __init__(self, websocket: WebSocket) -> None:
        self._websocket = websocket

    async def send(self, message: ToBrowser) -> None:
        await self._websocket.send_json(message.model_dump(mode="json"))


@router.websocket("/browser")
async def browser(websocket: WebSocket, settings: Annotated[Settings, Depends(get_settings)]) -> None:
    await websocket.accept()
    if not await authenticated(websocket, configured_token(settings)):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    services: AppServices | None = getattr(websocket.app.state, "services", None)
    if services is None:
        await websocket.close(code=status.WS_1011_INTERNAL_ERROR)
        return
    focus, link, here = services.focus, services.focus.browser, _Browser(websocket)
    await websocket.send_json({"type": "ready"})
    await here.send(link.told)
    link.attach(here)
    checking: set[asyncio.Task[None]] = set()
    try:
        while True:
            try:
                message = _messages.validate_json(await websocket.receive_text())
            except ValidationError:  # its keep-alive too
                continue
            match message:
                case BrowserPage():
                    if message.url:
                        link.used(here)
                    focus.page_in_front(message)
                case BrowserFine():
                    await focus.fine(message.url, message.title, whole_site=message.whole_site)
                case BrowserDone():
                    # On its own: a hardcore session looks at the work first, and asks this browser for the page.
                    checking.add(job := asyncio.create_task(focus.done_there(message.task_id)))
                    job.add_done_callback(checking.discard)
                case BrowserText():
                    link.answered(message)
                case BrowserEnd():
                    try:
                        await focus.end()
                    except Locked:  # its button is off; this is an older page
                        await here.send(link.told)
    except WebSocketDisconnect:
        return
    finally:
        link.detach(here)
