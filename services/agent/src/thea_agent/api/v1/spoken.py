"""Says a streamed reply out loud while it's still being written."""

import asyncio
import base64
import logging
import time
from collections.abc import AsyncIterator
from typing import Protocol

from thea_agent.api.v1.schemas import (
    StreamAudio,
    StreamDelta,
    StreamError,
    StreamEvent,
    StreamSpeechFailed,
    StreamTool,
)
from thea_agent.channels.voice import VoiceUnavailable
from thea_agent.runtime.speech import SentenceSplitter, speakable
from thea_contracts import SPEECH_SAMPLE_RATE

logger = logging.getLogger(__name__)

# About a minute and a half out loud. The rest of a longer reply is there to read, and speech costs credits.
MAX_SPOKEN_CHARS = 1200
# No new words for this long and the sentence reads as finished: say it. It's usually a lookup being written.
SETTLE_S = 0.12


class Mouth(Protocol):
    def synthesize(self, text: str, voice: str, previous_text: str | None) -> AsyncIterator[bytes]: ...


class _Stopwatch:
    """How long each stage of a spoken turn took. Times only, never words."""

    def __init__(self) -> None:
        self._began = time.perf_counter()
        self._marks: dict[str, int] = {}

    def mark(self, stage: str) -> None:
        self._marks.setdefault(stage, round((time.perf_counter() - self._began) * 1000))

    def log(self) -> None:
        if self._marks:
            logger.info("spoken turn %s", " ".join(f"{k}_ms={v}" for k, v in self._marks.items()))


async def _with_pauses(events: AsyncIterator[StreamEvent], pause_s: float) -> AsyncIterator[StreamEvent | None]:
    """The same events, with a None wherever nothing arrived for `pause_s` (once per gap)."""
    waiting: asyncio.Task[StreamEvent] | None = None
    try:
        while True:
            waiting = asyncio.ensure_future(anext(events))
            done, _ = await asyncio.wait({waiting}, timeout=pause_s)
            if not done:
                yield None
            try:
                event = await waiting
            except StopAsyncIteration:
                return
            yield event
    finally:
        if waiting is not None:
            waiting.cancel()


async def speak_along(
    events: AsyncIterator[StreamEvent], client: Mouth, voice: str | None
) -> AsyncIterator[StreamEvent]:
    """Passes a turn's events through untouched and adds the audio of each sentence as it's finished.

    Text never waits for speech, so `done` usually arrives while audio is still coming; the stream ends
    after both. Losing the voice is reported once and costs nothing else.
    """
    watch = _Stopwatch()
    out: asyncio.Queue[StreamEvent | None] = asyncio.Queue()
    sentences: asyncio.Queue[str | None] = asyncio.Queue()

    async def read() -> None:
        splitter = SentenceSplitter()
        announced = False  # she has said something, so a lookup needs no introduction
        try:
            async for event in _with_pauses(events, SETTLE_S):
                if event is None:
                    for sentence in splitter.settle():
                        announced = True
                        await sentences.put(sentence)
                    continue
                await out.put(event)
                ready: list[str] = []
                if isinstance(event, StreamDelta):
                    watch.mark("first_text")
                    ready = splitter.feed(event.text)
                elif isinstance(event, StreamTool):
                    ready = splitter.flush()  # "Let me check." is said while she checks, not after
                    if not ready and not announced and event.status == "running" and event.label:
                        ready = [f"{event.label}."]
                elif isinstance(event, StreamError) and event.reply:
                    ready = [*splitter.flush(), event.reply]
                for sentence in ready:
                    announced = True
                    await sentences.put(sentence)
            for sentence in splitter.flush():
                await sentences.put(sentence)
        finally:
            await sentences.put(None)

    async def say() -> None:
        previous: str | None = None
        spoken = 0
        while (sentence := await sentences.get()) is not None:
            watch.mark("first_sentence")
            text = speakable(sentence)
            if not any(c.isalnum() for c in text):
                continue
            if spoken + len(text) > MAX_SPOKEN_CHARS:
                return
            if voice is None:
                raise VoiceUnavailable("No voice is chosen in THEA's settings.")
            async for chunk in client.synthesize(text, voice, previous):
                watch.mark("first_audio")
                await out.put(StreamAudio(data=base64.b64encode(chunk).decode(), sample_rate=SPEECH_SAMPLE_RATE))
            previous, spoken = text, spoken + len(text)

    async def say_safely() -> None:
        try:
            await say()
        except VoiceUnavailable as err:
            await out.put(StreamSpeechFailed(detail=str(err)))
        except Exception as err:  # the reply matters more than hearing it
            logger.warning("speaking failed (%s)", type(err).__name__)
            await out.put(StreamSpeechFailed(detail="My voice isn't working."))

    async def both() -> None:
        try:
            await asyncio.gather(read(), say_safely())
        finally:
            watch.log()
            await out.put(None)

    work = asyncio.create_task(both())
    try:
        while (event := await out.get()) is not None:
            yield event
        await work  # a turn that raised still raises here
    finally:
        work.cancel()
