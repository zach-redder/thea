"""ElevenLabs text-to-speech, streamed. When it can't speak, `backup.py` does."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx

from thea_contracts import SPEECH_SAMPLE_RATE, Delivery

API = "https://api.elevenlabs.io"
# Their real-time model: first audio in ~100 ms, at half the credits of the slower ones.
MODEL = "eleven_v4_turbo"
BALANCE_TIMEOUT_S = 2.0


# What each delivery is for this model: a direction in the text, and a pace (1 is hers).
DELIVERIES: dict[Delivery, tuple[str, float]] = {
    "dry": ("[deadpan]", 0.97),
    "warm": ("[warmly]", 1.0),
    "soft": ("[softly]", 0.94),
    "quick": ("[matter-of-fact]", 1.12),
}


class SpeechUnavailable(Exception):
    """She can't speak right now. The message is safe to show."""


class OutOfCredits(SpeechUnavailable):
    """Nothing left on the ElevenLabs plan until it renews."""


_REASONS = {
    401: "ElevenLabs didn't accept the API key.",
    402: "ElevenLabs is out of credits.",
    404: "ElevenLabs doesn't have that voice.",
    422: "ElevenLabs couldn't say that.",
    429: "ElevenLabs is busy. Try again in a moment.",
}


def _failure(response: httpx.Response) -> SpeechUnavailable:
    # Out of credits also arrives as a 401; only their status word tells the two apart.
    if response.status_code == httpx.codes.PAYMENT_REQUIRED or "quota_exceeded" in response.text:
        return OutOfCredits(_REASONS[402])
    return SpeechUnavailable(_REASONS.get(response.status_code, "ElevenLabs isn't answering properly right now."))


class ElevenLabs:
    name = MODEL

    def __init__(self, api_key: str | None, http: httpx.AsyncClient) -> None:
        self._key = api_key
        self._http = http

    async def credits_left(self) -> int | None:
        """Costs nothing. None when it can't be told."""
        if not self._key:
            return None
        try:
            response = await self._http.get(
                f"{API}/v1/user/subscription", headers={"xi-api-key": self._key}, timeout=BALANCE_TIMEOUT_S
            )
            response.raise_for_status()
            plan = response.json()
            return int(plan["character_limit"]) - int(plan["character_count"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return None  # the key may not be allowed to see it

    async def stream(
        self, text: str, voice: str, previous_text: str | None = None, delivery: Delivery | None = None
    ) -> AsyncIterator[bytes]:
        if not self._key:
            raise SpeechUnavailable("ELEVENLABS_API_KEY isn't set.")
        body: dict[str, Any] = {"text": text, "model_id": MODEL}
        if delivery is not None:
            direction, speed = DELIVERIES[delivery]
            body |= {"text": f"{direction} {text}", "voice_settings": {"speed": speed}}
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
                    raise _failure(response)
                async for chunk in response.aiter_bytes():
                    yield chunk
        except httpx.HTTPError as err:
            raise SpeechUnavailable("ElevenLabs can't be reached.") from err
