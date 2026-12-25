"""Notes how long each stage of a turn took, for the Speed page. Times and tool names, never words."""

import logging
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from thea_agent.api.v1.schemas import (
    StreamAudio,
    StreamDelta,
    StreamDone,
    StreamError,
    StreamEvent,
    StreamSession,
    StreamTool,
)
from thea_agent.channels.base import ChannelKind
from thea_db.timing_store import TimingStore

logger = logging.getLogger(__name__)

_STAGES = (
    (StreamSession, "understood"),
    (StreamDelta, "first words"),
    (StreamAudio, "first sound"),
    (StreamDone | StreamError, "done"),
)


async def timed(
    events: AsyncIterator[StreamEvent], store: TimingStore, channel: ChannelKind
) -> AsyncIterator[StreamEvent]:
    began, at = time.perf_counter(), datetime.now(UTC)
    stages: dict[str, int] = {}
    running: dict[str, tuple[str, float]] = {}
    tools: list[dict[str, Any]] = []

    def ms(since: float) -> int:
        return round((time.perf_counter() - since) * 1000)

    async for event in events:
        for kind, name in _STAGES:
            if isinstance(event, kind):
                stages.setdefault(name, ms(began))
        if isinstance(event, StreamTool):
            if event.status == "running":
                running[event.call_id] = (event.name, time.perf_counter())
            elif event.call_id in running:
                name, since = running.pop(event.call_id)
                tools.append({"name": name, "ms": ms(since)})
        yield event
    try:
        listed = sorted(({"name": n, "ms": v} for n, v in stages.items()), key=lambda s: int(str(s["ms"])))
        await store.add({"at": at.isoformat(), "channel": channel.value, "stages": listed, "tools": tools})
    except Exception as err:  # measuring must never cost the reply
        logger.warning("couldn't keep the timings (%s)", type(err).__name__)
