"""The voice service's two jobs for clients: text -> ElevenLabs audio, and recorded audio -> text."""

import json
from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from thea_voice.config import Settings, get_settings
from thea_voice.input.stt import HearingUnavailable, UnreadableAudio
from thea_voice.main import create_app
from thea_voice.output.tts import ElevenLabs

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
