"""Says a streamed reply out loud while it's still being written."""

import asyncio
import base64
import logging
from collections.abc import AsyncIterator

from thea_agent.api.v1.schemas import (
    StreamAudio,
    StreamDelta,
    StreamError,
    StreamEvent,
    StreamSpeechFailed,
    StreamTool,
)
from thea_agent.channels.voice import VoiceClient, VoiceUnavailable
from thea_agent.runtime.speech import SentenceSplitter, speakable
from thea_contracts import SPEECH_SAMPLE_RATE

logger = logging.getLogger(__name__)

# About a minute and a half out loud. The rest of a longer reply is there to read, and speech costs credits.
MAX_SPOKEN_CHARS = 1200


async def speak_along(
    events: AsyncIterator[StreamEvent], client: VoiceClient, voice: str | None
) -> AsyncIterator[StreamEvent]:
    """Passes a turn's events through untouched and adds the audio of each sentence as it's finished.

    Text never waits for speech, so `done` usually arrives while audio is still coming; the stream ends
    after both. Losing the voice is reported once and costs nothing else.
    """
    out: asyncio.Queue[StreamEvent | None] = asyncio.Queue()
    sentences: asyncio.Queue[str | None] = asyncio.Queue()

    async def read() -> None:
        splitter = SentenceSplitter()
        try:
            async for event in events:
                await out.put(event)
                ready: list[str] = []
                if isinstance(event, StreamDelta):
                    ready = splitter.feed(event.text)
                elif isinstance(event, StreamTool):
                    ready = splitter.flush()  # "Let me check." is said while she checks, not after
                elif isinstance(event, StreamError) and event.reply:
                    ready = [*splitter.flush(), event.reply]
                for sentence in ready:
                    await sentences.put(sentence)
            for sentence in splitter.flush():
                await sentences.put(sentence)
        finally:
            await sentences.put(None)

    async def say() -> None:
        previous: str | None = None
        spoken = 0
        while (sentence := await sentences.get()) is not None:
            text = speakable(sentence)
            if not any(c.isalnum() for c in text):
                continue
            if spoken + len(text) > MAX_SPOKEN_CHARS:
                return
            if voice is None:
                raise VoiceUnavailable("No voice is chosen in THEA's settings.")
            async for chunk in client.synthesize(text, voice, previous):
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
            await out.put(None)

    work = asyncio.create_task(both())
    try:
        while (event := await out.get()) is not None:
            yield event
        await work  # a turn that raised still raises here
    finally:
        work.cancel()
