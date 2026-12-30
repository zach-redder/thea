"""The room's speaker, and everything the voice service does on behalf of the room."""

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
from tempfile import mkdtemp
from types import SimpleNamespace
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from thea_contracts import RoomActivity, RoomSettings, TriggerSource, VoicePrint, VoiceUtterance
from thea_voice.config import Settings, get_settings
from thea_voice.input.voiceprint import Voices
from thea_voice.main import create_app
from thea_voice.output.speakers import Interrupted, RoomSpeaker
from thea_voice.output.tts import ElevenLabs
from thea_voice.publisher import AgentLink
from thea_voice.room import Room

AUTH = {"Authorization": "Bearer t"}
SECOND = np.full(24_000, 1000, dtype="<i2").tobytes()


def played(speaker: RoomSpeaker, seconds: float) -> np.ndarray:
    out = bytearray(round(seconds * 24_000) * 2)
    speaker.fill(out)
    return np.frombuffer(bytes(out), dtype="<i2")


def test_audio_plays_in_order_and_then_there_is_silence() -> None:
    speaker = RoomSpeaker()
    speaker.write(SECOND, "r1")
    assert speaker.speaking
    first, second = played(speaker, 0.5), played(speaker, 1.0)
    assert (first == 1000).all()
    assert (second[:12_000] == 1000).all() and (second[12_000:] == 0).all()
    assert not speaker.speaking


def test_an_interrupted_reply_goes_quiet_and_stays_quiet() -> None:
    speaker = RoomSpeaker()
    speaker.write(SECOND, "r1")
    speaker.interrupt()
    assert not speaker.speaking and (played(speaker, 0.1) == 0).all()
    with pytest.raises(Interrupted):
        speaker.write(SECOND, "r1")
    speaker.write(SECOND, "r2")
    assert speaker.speaking


def test_interrupting_between_two_sentences_still_ends_that_reply() -> None:
    speaker = RoomSpeaker()
    speaker.write(SECOND, "r1")
    played(speaker, 2)
    speaker.interrupt()
    with pytest.raises(Interrupted):
        speaker.write(SECOND, "r1")


def test_a_chime_is_not_her_talking() -> None:
    speaker = RoomSpeaker()
    speaker.chime("wake")
    assert not speaker.speaking
    assert np.abs(played(speaker, 0.3)).max() > 200


def test_a_byte_cut_in_half_does_not_turn_into_noise() -> None:
    speaker = RoomSpeaker()
    speaker.write(SECOND[:3], "r1")
    speaker.write(SECOND[3:6], "r1")
    assert played(speaker, 3 / 24_000).tolist() == [1000, 1000, 1000]


def client(speaker: RoomSpeaker | None, handler: Callable[[httpx.Request], httpx.Response]) -> TestClient:
    class Ears:
        def warm_up(self) -> None: ...

        def transcribe(self, audio: bytes) -> str:
            return ""

    settings = Settings(thea_api_token=SecretStr("t"), voice_room=None)
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(mouth=ElevenLabs("key", http), ears=Ears(), speaker=speaker, reactions=Path(mkdtemp()))
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_speak_plays_in_the_room() -> None:
    speaker = RoomSpeaker()
    api = client(speaker, lambda r: httpx.Response(200, content=SECOND))
    body = {"text": "Hello.", "voice": "v", "reply_id": "r1"}
    assert api.post("/api/v1/speak", json=body, headers=AUTH).status_code == 200
    assert speaker.speaking
    speaker.interrupt()
    assert api.post("/api/v1/speak", json=body, headers=AUTH).status_code == 409


def test_speak_without_a_room_says_so() -> None:
    api = client(None, lambda r: httpx.Response(200, content=SECOND))
    response = api.post("/api/v1/speak", json={"text": "Hello.", "voice": "v"}, headers=AUTH)
    assert response.status_code == 503 and "speaker" in response.json()["detail"]


def test_the_room_endpoints_need_the_token() -> None:
    api = client(RoomSpeaker(), lambda r: httpx.Response(200, content=SECOND))
    assert api.post("/api/v1/speak", json={"text": "Hi", "voice": "v"}).status_code == 401
    assert api.get("/api/v1/room").status_code == 401
    assert api.get("/api/v1/room", headers=AUTH).json()["room"] is None


async def test_the_agent_gets_the_words_and_never_audio() -> None:
    seen: list[httpx.Request] = []

    def agent(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/api/v1/voice/room":
            return httpx.Response(200, json={"listening": True, "wake_word": "THEA awaken"})
        return httpx.Response(202)

    link = AgentLink("http://agent", "t", httpx.AsyncClient(transport=httpx.MockTransport(agent)))
    settings = await link.settings()
    assert settings is not None and (settings.listening, settings.wake_word) == (True, "THEA awaken")
    await link.publish(
        VoiceUtterance(source=TriggerSource.WAKE_WORD, transcript="hello", room="office", confidence=1.0)
    )
    await link.command("stop")
    await link.command("mute")
    calls: list[tuple[str, Any]] = [
        (r.url.path, json.loads(r.content) if r.content else None) for r in seen if r.method == "POST"
    ]
    assert calls[0][0] == "/api/v1/triggers" and calls[0][1]["transcript"] == "hello"
    assert [c[0] for c in calls[1:]] == ["/api/v1/stop", "/api/v1/voice/listening"]
    assert calls[2][1] == {"on": False}
    assert {r.headers["authorization"] for r in seen} == {"Bearer t"}


async def test_an_unreachable_agent_means_not_listening() -> None:
    def agent(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    link = AgentLink("http://agent", "t", httpx.AsyncClient(transport=httpx.MockTransport(agent)))
    assert await link.settings() is None
    assert not await link.publish(
        VoiceUtterance(source=TriggerSource.WAKE_WORD, transcript="hello", room="office", confidence=1.0)
    )


@pytest.mark.parametrize(("last", "asked"), [("Want me to move it?", True), ("Done.", False)])
def test_the_speaker_knows_whether_she_asked_something(last: str, asked: bool) -> None:
    speaker = RoomSpeaker()
    speaker.saying("Is that so?")
    speaker.saying(last)
    assert speaker.asked_back is asked


class FakeAgent:
    def __init__(self) -> None:
        self.on: bool | None = True
        self.reachable = True
        self.commands: list[str] = []
        self.states: list[str] = []

    async def settings(self) -> RoomSettings | None:
        return RoomSettings(listening=self.on) if self.reachable and self.on is not None else None

    async def publish(self, utterance: VoiceUtterance) -> bool:
        return self.reachable

    async def activity(self, now: RoomActivity) -> bool:
        self.states.append(now.state)
        return self.reachable

    async def command(self, command: str) -> bool:
        self.commands.append(command)
        if self.reachable and command == "mute":
            self.on = False
        return self.reachable


class QuietRoom(Room):
    """A room whose devices are pretend."""

    opened = 0

    def _open(self) -> None:
        self.opened += 1
        self._listener.reset()
        self._stream, self._last_frame = SimpleNamespace(close=lambda: None), time.monotonic()


def quiet_room(agent: FakeAgent) -> QuietRoom:
    return QuietRoom("office", agent=agent, speaker=RoomSpeaker(), transcribe=lambda a: "")  # type: ignore[arg-type]


async def test_stop_listening_closes_the_microphone_even_if_the_agent_is_gone() -> None:
    agent = FakeAgent()
    room = quiet_room(agent)
    await room._check()
    assert room.status().listening

    agent.reachable = False
    room._command("mute")
    await room._check()
    assert not room.status().listening

    agent.reachable = True  # back, and its switch still says on: the spoken "off" has to reach it first
    await room._check()
    assert not room.status().listening and agent.on is False

    agent.on = True  # switched on again on purpose
    await room._check()
    assert room.status().listening


async def test_every_screen_is_told_what_the_room_is_doing_in_order() -> None:
    agent = FakeAgent()
    room = quiet_room(agent)
    telling = asyncio.create_task(room.run())
    await asyncio.sleep(0.05)
    for doing in ("listening", "hearing", "idle"):
        room._doing(doing)
    await asyncio.sleep(0.05)
    telling.cancel()
    await asyncio.gather(telling, return_exceptions=True)
    assert agent.states == ["listening", "hearing", "idle"]


async def test_the_app_can_only_wake_a_room_that_is_listening() -> None:
    room = quiet_room(FakeAgent())
    assert not room.wake()
    await room._check()
    assert room.wake()


def test_a_room_that_is_not_there_cannot_be_woken() -> None:
    app = client(None, lambda r: httpx.Response(200))
    assert app.post("/api/v1/room/wake", headers=AUTH).status_code == 409


def test_all_she_has_yet_to_say_counts_as_her_words_and_then_fades(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [100.0]
    monkeypatch.setattr("thea_voice.output.speakers.time.monotonic", lambda: now[0])
    speaker = RoomSpeaker()
    for i in range(9):
        speaker.saying(f"Sentence{i}.")
        speaker.write(b"\0\0" * 100, "r")
    assert "Sentence0" in speaker.her_words and "Sentence8" in speaker.her_words
    speaker.fill(bytearray(200))  # the first one is out
    now[0] += 60
    assert "Sentence0" not in speaker.her_words and "Sentence1" in speaker.her_words
    speaker.interrupt()
    now[0] += 60
    assert speaker.her_words == ""


class FakeRoom:
    def __init__(self) -> None:
        self.asked: list[str] = []
        self.open = True

    async def run(self) -> None: ...

    def voiceprint(self) -> VoicePrint:
        return VoicePrint(available=True, known=False, learning=bool(self.asked), needed=20)

    def set_voiceprint(self, do: str) -> bool:
        self.asked.append(do)
        return self.open


def test_learning_a_voice_is_asked_for_over_the_api(monkeypatch: pytest.MonkeyPatch) -> None:
    room = FakeRoom()
    api = client(RoomSpeaker(), lambda r: httpx.Response(200))
    assert api.get("/api/v1/voiceprint").status_code == 401
    assert api.post("/api/v1/voiceprint", json={"do": "learn"}).status_code == 401
    nobody = api.get("/api/v1/voiceprint", headers=AUTH).json()
    assert nobody["available"] is False
    assert api.post("/api/v1/voiceprint", json={"do": "learn"}, headers=AUTH).status_code == 409
    monkeypatch.setattr("thea_voice.main.make_room", lambda *a, **k: room)
    settings = Settings(thea_api_token=SecretStr("t"), voice_room="office", elevenlabs_api_key=None)
    monkeypatch.setattr("thea_voice.main.get_settings", lambda: settings)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    api = TestClient(app)
    assert api.post("/api/v1/voiceprint", json={"do": "learn"}, headers=AUTH).json()["learning"] is True
    room.open = False
    assert api.post("/api/v1/voiceprint", json={"do": "learn"}, headers=AUTH).status_code == 409
    assert api.post("/api/v1/voiceprint", json={"do": "sing"}, headers=AUTH).status_code == 422
    assert room.asked == ["learn", "learn"]


def test_a_voice_is_only_learned_while_the_room_listens(tmp_path: Path) -> None:
    link = AgentLink("http://agent", "t", httpx.AsyncClient())
    voices = Voices(tmp_path / "v.json", embed=lambda audio: np.array([1.0], dtype=np.float32))
    room = Room("office", agent=link, speaker=RoomSpeaker(), transcribe=lambda audio: "", voices=voices)
    assert not room.set_voiceprint("learn") and not room.voiceprint().learning
    room._stream = object()
    assert room.set_voiceprint("learn") and room.voiceprint().learning
    assert room.set_voiceprint("cancel") and not room.voiceprint().learning
    room._stream = None
    assert room.set_voiceprint("forget")


async def test_the_dashboard_can_silence_the_room() -> None:
    speaker = RoomSpeaker()
    speaker.write(b"\x01\x00" * 4000, "reply")
    app = client(speaker, lambda r: httpx.Response(200))
    assert app.post("/api/v1/room/hush").status_code == 401
    assert app.post("/api/v1/room/hush", headers=AUTH).status_code == 202
    assert not speaker.speaking


# --- "mm-hm": she reacts before she answers


def test_a_reaction_is_not_her_answering_and_the_answer_waits_for_it() -> None:
    speaker = RoomSpeaker()
    speaker.murmur("Mm-hm.", np.full(2400, 500, dtype="<i2").tobytes(), "r1")
    assert not speaker.speaking
    speaker.write(SECOND, "r1")
    assert speaker.queued == pytest.approx(1.1 + 0.12, abs=0.01)
    heard = played(speaker, 1.5)
    assert (heard[:2400] == 500).all() and heard.max() == 1000  # one after the other, never both at once
    assert (heard == 1000).sum() == 24_000


def test_nobody_reacts_to_what_was_already_interrupted() -> None:
    speaker = RoomSpeaker()
    speaker.murmur("Mm-hm.", SECOND, "r1")
    speaker.interrupt()
    assert (played(speaker, 0.5) == 0).all()
    with pytest.raises(Interrupted):
        speaker.murmur("Mm-hm.", SECOND, "r1")


def test_the_microphone_hearing_her_reaction_is_recognised() -> None:
    speaker = RoomSpeaker()
    speaker.murmur("Let's see.", SECOND, "r1")
    assert speaker.murmured("Let\u2019s see")
    assert not speaker.murmured("let's see what's on tonight")


def test_speak_says_when_the_sentence_begins() -> None:
    speaker = RoomSpeaker()
    api = client(speaker, lambda r: httpx.Response(200, content=SECOND))
    body = {"text": "Hello.", "voice": "v", "reply_id": "r1"}
    assert api.post("/api/v1/speak", json=body, headers=AUTH).json()["starts_in"] == 0
    assert 0.5 < api.post("/api/v1/speak", json=body, headers=AUTH).json()["starts_in"] <= 1


def test_a_reaction_in_the_room_does_not_count_as_talking() -> None:
    speaker = RoomSpeaker()
    api = client(speaker, lambda r: httpx.Response(200, content=SECOND))
    body = {"text": "Mm-hm.", "voice": "v", "reply_id": "r1", "reaction": True}
    assert api.post("/api/v1/speak", json=body, headers=AUTH).status_code == 200
    assert not speaker.speaking and speaker.queued > 1
