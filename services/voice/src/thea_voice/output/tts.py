"""ElevenLabs text-to-speech, streamed. A local fallback (e.g. Piper) can sit behind the same interface."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx

from thea_contracts import SPEECH_SAMPLE_RATE

API = "https://api.elevenlabs.io"
# Their real-time model: first audio in ~100 ms, at half the credits of the slower ones.
MODEL = "eleven_v4_turbo"


class SpeechUnavailable(Exception):
    """She can't speak right now. The message is safe to show."""


_REASONS = {
    401: "ElevenLabs didn't accept the API key.",
    402: "ElevenLabs is out of credits.",
    404: "ElevenLabs doesn't have that voice.",
    422: "ElevenLabs couldn't say that.",
    429: "ElevenLabs is busy. Try again in a moment.",
}


def _reason(response: httpx.Response) -> str:
    # Out of credits also arrives as a 401; only their status word tells the two apart.
    if "quota_exceeded" in response.text:
        return _REASONS[402]
    return _REASONS.get(response.status_code, "ElevenLabs isn't answering properly right now.")


class ElevenLabs:
    def __init__(self, api_key: str | None, http: httpx.AsyncClient) -> None:
        self._key = api_key
        self._http = http

    async def stream(self, text: str, voice: str, previous_text: str | None = None) -> AsyncIterator[bytes]:
        if not self._key:
            raise SpeechUnavailable("ELEVENLABS_API_KEY isn't set.")
        body = {"text": text, "model_id": MODEL}
        if previous_text:
            body["previous_text"] = previous_text
        try:
            async with self._http.stream(
                "POST",
                f"{API}/v1/text-to-speech/{voice}/stream",
                params={"output_format": f"pcm_{SPEECH_SAMPLE_RATE}"},
                headers={"xi-api-key": self._key},
                json=body,
            ) as response:
                if response.status_code != httpx.codes.OK:
                    await response.aread()
                    raise SpeechUnavailable(_reason(response))
                async for chunk in response.aiter_bytes():
                    yield chunk
        except httpx.HTTPError as err:
            raise SpeechUnavailable("ElevenLabs can't be reached.") from err
