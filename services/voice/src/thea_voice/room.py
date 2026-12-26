"""Runs a room: opens this computer's microphone while listening is switched on, and closes it when it isn't.

The agent holds the switch (thea.config.is_listening). Off means the device is released, not ignored.
"""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
import time
from collections.abc import Callable, Coroutine
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
import numpy as np

from thea_contracts import RoomActivity, RoomStatus, TranscriptLine, VoicePrint, VoiceUtterance
from thea_voice.buffer import Audio
from thea_voice.input.calls import Calls
from thea_voice.input.computer import ComputerSound, Sound, SoundReader
from thea_voice.input.stt import HearingUnavailable
from thea_voice.input.vad import FRAME_SAMPLES, SAMPLE_RATE, VoiceDetector
from thea_voice.input.voiceprint import Voices, Who
from thea_voice.input.wake_word import WakePhrase
from thea_voice.output.speakers import RoomSpeaker
from thea_voice.pipeline import Command, Doing, Listener
from thea_voice.publisher import AgentLink

logger = logging.getLogger(__name__)

CHECK_S = 2.0  # how quickly the switch takes effect
SILENT_S = 3.0  # a live microphone always sends frames; this long without one and it's gone
MAX_WAITING = 300  # ~10 s of frames, if this computer is too busy to keep up

LOOK_S = 10.0  # how often to check that the PC's sound still goes to the same place

NO_MIC = "I can't open the microphone on this computer."
NO_AGENT = "I can't reach my agent."
NO_PC_SOUND = "The transcript only has the microphone: I can't hear what this PC plays."


class Room:
    def __init__(
        self,
        name: str,
        *,
        agent: AgentLink,
        speaker: RoomSpeaker,
        transcribe: Callable[[Audio], str],
        microphone: str | None = None,
        computer: Callable[[Callable[[str], None]], Sound] | None = None,
        voices: Voices | None = None,
    ) -> None:
        self._name = name
        self._agent = agent
        self._speaker = speaker
        self._microphone = microphone
        self._reader = ThreadPoolExecutor(1, thread_name_prefix="transcribe")
        self._transcribe = transcribe
        self._sound = computer(self._note_computer) if computer else ComputerSound(self._computer_reader)
        self._sound_on = False
        self._sound_checked = 0.0
        self._sound_problem: str | None = None
        self._voices = voices or Voices()
        self._recognizer = ThreadPoolExecutor(1, thread_name_prefix="voices")
        self._listener = Listener(
            room=name,
            wake=WakePhrase(None),
            transcribe=transcribe,
            speaker=speaker,
            publish=self._publish,
            command=self._command,
            submit=self._submit,
            note=self._note,
            activity=self._doing,
            identify=self._identify,
            learn=self._learn,
            knows=lambda: self._voices.known,
        )
        self._frames: queue.Queue[bytes | None] = queue.Queue(MAX_WAITING)
        self._stream: Any = None
        self._thread: threading.Thread | None = None
        self._last_frame = 0.0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake: str | None = None
        self._problem: str | None = None
        self._calls = Calls()
        self._call: str | None = None  # the program that has the microphone now
        self._muted = False  # told to stop listening, and the agent's switch doesn't say so yet
        self._changed = asyncio.Event()
        self._activity: asyncio.Queue[Doing] = asyncio.Queue()
        self._sending: set[Future[None]] = set()

    def status(self) -> RoomStatus:
        return RoomStatus(
            room=self._name,
            listening=self._stream is not None,
            problem=self._problem or self._sound_problem,
            needs_name=self._listener.needs_name,
            call=self._call,
        )

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        telling = asyncio.create_task(self._tell())
        self._recognizer.submit(self._voices.warm_up)
        try:
            while True:
                await self._check()
                try:
                    await asyncio.wait_for(self._changed.wait(), CHECK_S)
                except TimeoutError:
                    pass
                self._changed.clear()
        finally:
            telling.cancel()
            self._sound.close()
            self._close()
            self._speaker.close()
            self._reader.shutdown(wait=False, cancel_futures=True)
            self._recognizer.shutdown(wait=False, cancel_futures=True)

    def wake(self) -> bool:
        """Listen as if someone had said her name (a tap on the orb). False when the microphone is closed."""
        if self._stream is None:
            return False
        self._listener.open_floor()
        return True

    def voiceprint(self) -> VoicePrint:
        return self._voices.status()

    def set_voiceprint(self, do: Literal["learn", "cancel", "forget"]) -> bool:
        """False when it can't learn now: the microphone is closed, or the model isn't here."""
        if do == "learn":
            return self._stream is not None and self._voices.start()
        if do == "cancel":
            self._voices.cancel()
        else:
            self._voices.forget()
        return True

    async def _tell(self) -> None:
        """One at a time, so screens see the states in the order they happened. Losing one costs nothing."""
        while True:
            doing = await self._activity.get()
            await self._agent.activity(RoomActivity(room=self._name, state=doing))

    async def _check(self) -> None:
        if self._muted:
            # The microphone closes first, whatever the agent says, and stays closed until its switch agrees.
            await self._hear_computer(False)
            if self._stream is not None:
                await asyncio.to_thread(self._close)
            self._muted = not await self._agent.command("mute")
            self._problem = NO_AGENT if self._muted else None
            return
        wanted = await self._agent.settings()
        if wanted is None or not wanted.listening:
            self._problem = NO_AGENT if wanted is None else None
            await self._hear_computer(False)
            if self._stream is not None:
                await asyncio.to_thread(self._close)
            return
        if wanted.wake_word != self._wake:
            self._wake = wanted.wake_word
            self._listener.wake = WakePhrase(wanted.wake_word)
        self._listener.asleep, self._listener.recording = wanted.asleep, wanted.recording
        self._listener.phrases, self._listener.name_only = frozenset(wanted.phrases), wanted.name_only
        self._call = await asyncio.to_thread(self._calls.now)
        self._listener.on_call = self._call is not None
        if self._stream is not None and time.monotonic() - self._last_frame > SILENT_S:
            logger.warning("the microphone stopped; opening it again")
            await asyncio.to_thread(self._close)
        if self._stream is None:
            try:
                await asyncio.to_thread(self._open)
                self._problem = None
            except Exception as err:  # unplugged, in use, or no permission: keep trying quietly
                await asyncio.to_thread(self._close)
                problem = str(err) if isinstance(err, HearingUnavailable) else NO_MIC
                if problem != self._problem:
                    logger.warning("the room isn't listening (%s)", type(err).__name__)
                self._problem = problem

        await self._hear_computer(wanted.recording and self._stream is not None)

    async def _hear_computer(self, wanted: bool) -> None:
        """What the PC plays is listened to only while a transcript runs."""
        try:
            if self._sound_on and wanted and time.monotonic() - self._sound_checked > LOOK_S:
                self._sound_checked = time.monotonic()
                if await asyncio.to_thread(self._sound.moved):
                    self._sound_on = False
                    await asyncio.to_thread(self._sound.close)
            if wanted != self._sound_on:
                self._sound_on = False
                await asyncio.to_thread(self._sound.start if wanted else self._sound.close)
                self._sound_on, self._sound_checked = wanted, time.monotonic()
            self._sound_problem = None
        except Exception as err:  # no such device, or not Windows: the microphone still counts
            if self._sound_problem is None:
                logger.warning("can't hear what this PC plays (%s)", type(err).__name__)
            self._sound_on, self._sound_problem = False, NO_PC_SOUND
            await asyncio.to_thread(self._sound.close)

    # --- devices (blocking)

    def _open(self) -> None:
        try:
            import sounddevice as sd
        except (ImportError, OSError) as err:
            raise HearingUnavailable("Room audio isn't installed on this computer.") from err
        detect = VoiceDetector()
        # PortAudio only notices plugged-in devices when it starts.
        self._speaker.close()
        sd._terminate()
        sd._initialize()
        self._speaker.open()
        frames: queue.Queue[bytes | None] = queue.Queue(MAX_WAITING)
        self._frames = frames
        self._listener.reset()

        def callback(data: Any, count: int, when: Any, status: Any) -> None:
            self._last_frame = time.monotonic()
            try:
                frames.put_nowait(bytes(data))
            except queue.Full:
                pass

        stream = sd.RawInputStream(
            samplerate=SAMPLE_RATE,
            blocksize=FRAME_SAMPLES,
            channels=1,
            dtype="int16",
            device=self._microphone,
            callback=callback,
        )
        self._last_frame = time.monotonic()
        stream.start()
        self._stream = stream
        self._thread = threading.Thread(target=self._listen, args=(frames, detect), name="room", daemon=True)
        self._thread.start()
        logger.info("listening in the %s", self._name)

    def _close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is None:
            return
        stream.close()
        try:
            self._frames.put(None, timeout=1)
        except queue.Full:
            pass
        if self._thread is not None:
            self._thread.join(timeout=2)
        logger.info("stopped listening in the %s", self._name)

    def _listen(self, frames: queue.Queue[bytes | None], detect: VoiceDetector) -> None:
        while (data := frames.get()) is not None and not self._muted:
            try:
                frame: Audio = (np.frombuffer(data, dtype="<i2") / 32768).astype(np.float32)
                self._listener.feed(frame, detect(frame))
            except Exception as err:  # the room must keep listening; types only, never words
                logger.warning("a moment of listening failed (%s)", type(err).__name__)

    # --- from the listening thread

    def _submit(self, work: Callable[[], str]) -> Future[str]:
        return self._reader.submit(work)

    def _identify(self, audio: Audio) -> Future[Who | None]:
        if self._voices.known:
            return self._recognizer.submit(self._voices.who, audio)
        nobody: Future[Who | None] = Future()
        nobody.set_result(None)
        return nobody

    def _learn(self, audio: Audio) -> bool:
        if not self._voices.learning:
            return False

        def learn() -> None:
            try:
                if self._voices.learn(audio):
                    self._speaker.chime("heard")
            except Exception as err:
                logger.warning("couldn't learn from that (%s)", type(err).__name__)

        self._recognizer.submit(learn)
        return True

    def _publish(self, utterance: VoiceUtterance) -> None:
        self._send(self._agent.publish(utterance))

    def _note(self, words: str, source: Literal["room", "computer"] = "room") -> None:
        self._send(self._agent.note(TranscriptLine(text=words[:4000], at=datetime.now(UTC), source=source)))

    def _note_computer(self, words: str) -> None:
        self._note(words, "computer")

    def _computer_reader(self, detect: VoiceDetector) -> SoundReader:
        return SoundReader(
            detect=detect,
            transcribe=self._transcribe,
            submit=self._submit,
            note=self._note_computer,
            her_words=lambda: self._speaker.her_words,
        )

    def _doing(self, doing: Doing) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._activity.put_nowait, doing)

    def _command(self, command: Command) -> None:
        if command == "mute":
            self._muted = True
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self._changed.set)
            return
        self._send(self._agent.command(command))

    def _send(self, call: Coroutine[Any, Any, bool]) -> None:
        async def send() -> None:
            if not await call:
                self._speaker.chime("failed")

        if self._loop is None:
            call.close()
            return
        future = asyncio.run_coroutine_threadsafe(send(), self._loop)
        self._sending.add(future)
        future.add_done_callback(self._sending.discard)


def make_room(
    name: str,
    *,
    agent_url: str,
    token: str | None,
    http: httpx.AsyncClient,
    speaker: RoomSpeaker,
    transcribe: Callable[[Audio], str],
    microphone: str | None,
) -> Room:
    return Room(
        name, agent=AgentLink(agent_url, token, http), speaker=speaker, transcribe=transcribe, microphone=microphone
    )
