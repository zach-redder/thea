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
    StreamSaying,
    StreamSpeechFailed,
    StreamTone,
    StreamTool,
)
from thea_agent.channels.voice import VoiceUnavailable
from thea_agent.runtime.speech import SentenceSplitter, speakable
from thea_contracts import SPEECH_SAMPLE_RATE, Delivery

logger = logging.getLogger(__name__)

# About a minute and a half out loud. The rest of a longer reply is there to read, and speech costs credits.
MAX_SPOKEN_CHARS = 1200
# No new words for this long and the sentence reads as finished: say it. It's usually a lookup being written.
SETTLE_S = 0.12
# Nothing to say after this long, and she lets on that she heard. Lights and the like are done sooner than that.
REACT_S = 0.3


class Mouth(Protocol):
    starts_in: float  # seconds until the last sentence is heard, when it plays somewhere else

    def synthesize(
        self,
        text: str,
        voice: str,
        previous_text: str | None,
        delivery: Delivery | None = None,
        reaction: bool = False,
    ) -> AsyncIterator[bytes]: ...


def audio(chunk: bytes) -> StreamAudio:
    return StreamAudio(data=base64.b64encode(chunk).decode(), sample_rate=SPEECH_SAMPLE_RATE)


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
    events: AsyncIterator[StreamEvent],
    client: Mouth,
    voice: str | None,
    *,
    reaction: str | None = None,
    usual: Delivery | None = None,
) -> AsyncIterator[StreamEvent]:
    """Passes a turn's events through untouched and adds the audio of each sentence as it's finished.

    Text never waits for speech, so `done` usually arrives while audio is still coming; the stream ends
    after both. Losing the voice is reported once and costs nothing else. `reaction` is said if there's nothing
    else to say yet; `usual` is how she sounds where she didn't choose herself.
    """
    watch = _Stopwatch()
    out: asyncio.Queue[StreamEvent | None] = asyncio.Queue()
    sentences: asyncio.Queue[tuple[str, Delivery | None] | None] = asyncio.Queue()

    something = asyncio.Event()  # to say, or nothing more to come

    async def read() -> None:
        splitter = SentenceSplitter()
        announced = False  # she has said something, so a lookup needs no introduction
        tone: Delivery | None = None

        async def add(ready: list[str]) -> None:
            nonlocal announced, tone
            for sentence in ready:
                await sentences.put((sentence, tone or usual))
                something.set()
                announced, tone = True, None

        try:
            async for event in _with_pauses(events, SETTLE_S):
                if event is None:
                    await add(splitter.settle())
                    continue
                if isinstance(event, StreamTone):
                    await add(splitter.flush())
                    tone = event.delivery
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
                await add(ready)
            await add(splitter.flush())
        finally:
            await sentences.put(None)
            something.set()

    async def react(words: str, voice: str) -> None:
        try:
            # Quiet at night too; otherwise there'd be four of each to make.
            async for chunk in client.synthesize(words, voice, None, usual, reaction=True):
                watch.mark("reaction")
                await out.put(audio(chunk))
        except VoiceUnavailable as err:
            logger.info("couldn't react (%s)", err.status)  # if it matters, the answer will say so

    async def say() -> None:
        previous: str | None = None
        spoken = 0
        if reaction is not None and voice is not None:
            try:
                await asyncio.wait_for(something.wait(), REACT_S)
            except TimeoutError:
                await react(reaction, voice)
        while (following := await sentences.get()) is not None:
            sentence, delivery = following
            watch.mark("first_sentence")
            text = speakable(sentence)
            if not any(c.isalnum() for c in text):
                continue
            if spoken + len(text) > MAX_SPOKEN_CHARS:
                return
            if voice is None:
                raise VoiceUnavailable("No voice is chosen in THEA's settings.")
            begun = False
            async for chunk in client.synthesize(text, voice, previous, delivery):
                watch.mark("first_audio")
                if not begun:
                    begun = True
                    await out.put(StreamSaying(text=text))
                await out.put(audio(chunk))
            if not begun:  # it plays in a room
                await out.put(StreamSaying(text=text, in_ms=round(client.starts_in * 1000)))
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
