from fastapi import APIRouter, Depends

from thea_agent.api.v1 import (
    approvals,
    attentive,
    browser,
    chat,
    control,
    desktop,
    eyes,
    focus,
    home,
    integrations,
    memory,
    modes,
    phone,
    push,
    realtime,
    records,
    sessions,
    stats,
    tasks,
    transcripts,
    triggers,
    voice,
    workbench,
)
from thea_agent.core.security import require_token

router = APIRouter(prefix="/api/v1")
for module in (
    chat,
    sessions,
    memory,
    approvals,
    triggers,
    phone,
    push,
    stats,
    tasks,
    focus,
    control,
    integrations,
    voice,
    eyes,
    home,
    attentive,
    modes,
    transcripts,
    records,
    workbench,
):
    router.include_router(module.router, dependencies=[Depends(require_token)])
# Browsers can't send headers on a WebSocket, so /ws checks the token in its first message (realtime.py).
router.include_router(realtime.router)
router.include_router(desktop.router)
router.include_router(browser.router)
