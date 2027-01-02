"""The voice service's two jobs for clients: text -> ElevenLabs audio, and recorded audio -> text."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from thea_voice.config import Settings, get_settings
from thea_voice.input.stt import HearingUnavailable, UnreadableAudio
from thea_voice.main import create_app
from thea_voice.output.kept import Kept
from thea_voice.output.tts import ElevenLabs, SpeechUnavailable

AUTH = {"Authorization": "Bearer t"}
SAY = {"text": "Hello.", "voice": "voice-1"}


class FakeEars:
    def __init__(self, text: str = "", error: Exception | None = None) -> None:
        self.text, self.error, self.heard = text, error, b""

    def warm_up(self) -> None: ...

    def transcribe(self, audio: bytes) -> str:
        self.heard = audio
        if self.error:
            raise self.error
        return self.text


def client(
    handler: Callable[[httpx.Request], httpx.Response] | None = None, ears: FakeEars | None = None
) -> TestClient:
    settings = Settings(thea_api_token=SecretStr("t"), elevenlabs_api_key=SecretStr("key"))
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler or (lambda r: httpx.Response(500))))
    app = create_app(mouth=ElevenLabs("key", http), ears=ears or FakeEars())
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_synthesize_streams_pcm_from_elevenlabs() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"\x01\x00\x02\x00")

    response = client(handler).post("/api/v1/synthesize", json={**SAY, "previous_text": "Hi."}, headers=AUTH)

    assert response.status_code == 200
    assert response.content == b"\x01\x00\x02\x00"
    assert response.headers["content-type"] == "audio/pcm"
    [request] = seen
    assert request.url.path == "/v1/text-to-speech/voice-1/stream"
    assert request.url.params["output_format"] == "pcm_24000"
    assert request.headers["xi-api-key"] == "key"
    body = json.loads(request.content)
    assert (body["text"], body["previous_text"]) == ("Hello.", "Hi.")


@pytest.mark.parametrize(
    ("answer", "left"),
    [
        (httpx.Response(200, json={"character_count": 400, "character_limit": 30_000}), 29_600),
        (httpx.Response(401, json={"detail": {"status": "missing_permissions"}}), None),
        (httpx.Response(200, text="not json"), None),
    ],
)
def test_the_balance_is_read_without_saying_anything(answer: httpx.Response, left: int | None) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return answer

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert asyncio.run(ElevenLabs("key", http).credits_left()) == left
    assert seen == ["/v1/user/subscription"]


@pytest.mark.parametrize(
    ("status", "says"),
    [(401, "key"), (402, "credits"), (429, "busy"), (404, "voice"), (500, "ElevenLabs")],
)
def test_a_provider_failure_is_a_plain_502(status: int, says: str) -> None:
    response = client(lambda r: httpx.Response(status, json={"detail": {"message": "secret internals"}})).post(
        "/api/v1/synthesize", json=SAY, headers=AUTH
    )
    assert response.status_code == 502
    assert says in response.json()["detail"]
    assert "secret internals" not in response.text


def test_running_out_of_credits_is_told_apart_from_a_bad_key() -> None:
    quota = httpx.Response(401, json={"detail": {"status": "quota_exceeded"}})
    detail = client(lambda r: quota).post("/api/v1/synthesize", json=SAY, headers=AUTH).json()["detail"]
    assert "credits" in detail


def test_an_unreachable_provider_is_a_502() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    assert client(handler).post("/api/v1/synthesize", json=SAY, headers=AUTH).status_code == 502


def test_a_voice_id_cannot_change_the_request_path() -> None:
    response = client(lambda r: httpx.Response(200, content=b"xx")).post(
        "/api/v1/synthesize", json={"text": "Hi.", "voice": "../../v1/user"}, headers=AUTH
    )
    assert response.status_code == 422


def test_transcribe_returns_the_words() -> None:
    ears = FakeEars("What's on today?")
    response = client(ears=ears).post("/api/v1/transcribe", content=b"audio", headers=AUTH)
    assert response.json()["text"] == "What's on today?"
    assert ears.heard == b"audio"


def test_transcribe_says_whether_it_was_for_her() -> None:
    def score(words: str) -> float:
        response = client(ears=FakeEars(words)).post("/api/v1/transcribe", content=b"audio", headers=AUTH)
        return float(response.json()["addressed"])

    assert score("Wait, cancel that.") >= 0.8 > 0.5 > score("Where did I put my keys?")


@pytest.mark.parametrize(("error", "status"), [(HearingUnavailable("not installed"), 503), (UnreadableAudio(), 422)])
def test_transcribe_failures(error: Exception, status: int) -> None:
    response = client(ears=FakeEars(error=error)).post("/api/v1/transcribe", content=b"audio", headers=AUTH)
    assert response.status_code == status


def test_an_oversized_recording_is_refused() -> None:
    ears = FakeEars("x")
    response = client(ears=ears).post("/api/v1/transcribe", content=b"0" * (10 * 1024 * 1024 + 1), headers=AUTH)
    assert response.status_code == 413
    assert ears.heard == b""


@pytest.mark.parametrize("path", ["/api/v1/synthesize", "/api/v1/transcribe"])
def test_both_need_the_token(path: str) -> None:
    assert client().post(path, json=SAY).status_code == 401


# --- delivery and quick reactions


def spoken(command: dict[str, object]) -> dict[str, object]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"\x01\x00")

    assert client(handler).post("/api/v1/synthesize", json={**SAY, **command}, headers=AUTH).status_code == 200
    body: dict[str, object] = json.loads(seen[0].content)
    return body


def test_how_she_says_it_becomes_a_direction_and_a_pace() -> None:
    plain, dry, quick, soft = (spoken({"delivery": d}) for d in (None, "dry", "quick", "soft"))
    assert plain["text"] == "Hello." and "voice_settings" not in plain
    assert dry["text"] == "[deadpan] Hello."
    assert quick["voice_settings"]["speed"] > 1 > soft["voice_settings"]["speed"]  # type: ignore[index]


def test_an_unknown_delivery_is_refused() -> None:
    assert client().post("/api/v1/synthesize", json={**SAY, "delivery": "[shouts]"}, headers=AUTH).status_code == 422


async def test_a_reaction_is_made_once_and_then_kept(tmp_path: Path) -> None:
    made: list[str] = []

    class Mouth:
        name = "hers"

        async def stream(
            self, text: str, voice: str, previous_text: str | None = None, delivery: str | None = None
        ) -> AsyncIterator[bytes]:
            made.append(text)
            yield b"\x01\x00"
            yield b"\x02\x00"

    for _ in range(2):  # the second time she was started again
        kept = Kept(Mouth(), tmp_path)
        assert await kept.get("Mm-hm.", "v") == b"\x01\x00\x02\x00"
        assert await kept.get("Mm-hm.", "v") == b"\x01\x00\x02\x00"
    assert made == ["Mm-hm."]
    await Kept(Mouth(), tmp_path).get("Mm-hm.", "another")
    assert len(made) == 2


def test_half_a_reaction_is_not_kept(tmp_path: Path) -> None:
    class Broken:
        name = "hers"

        async def stream(
            self, text: str, voice: str, previous_text: str | None = None, delivery: str | None = None
        ) -> AsyncIterator[bytes]:
            yield b"\x01\x00"
            raise SpeechUnavailable("gone")

    with pytest.raises(SpeechUnavailable):
        asyncio.run(Kept(Broken(), tmp_path).get("Mm-hm.", "v"))
    assert not list(tmp_path.iterdir())
