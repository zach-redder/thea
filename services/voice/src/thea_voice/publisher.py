"""The voice service's calls to the agent: words that were meant for her, and "stop". Never audio."""

from __future__ import annotations

import logging

import httpx
from pydantic import ValidationError

from thea_contracts import RoomActivity, RoomSettings, TranscriptLine, VoiceUtterance
from thea_voice.pipeline import Command

logger = logging.getLogger(__name__)


class AgentLink:
    def __init__(self, base_url: str, token: str | None, http: httpx.AsyncClient) -> None:
        self._url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._http = http

    async def settings(self) -> RoomSettings | None:
        """None when the agent can't be asked. Then nobody listens: there'd be no one to answer."""
        try:
            response = await self._http.get(f"{self._url}/api/v1/voice/room", headers=self._headers)
            return RoomSettings.model_validate(response.json()) if response.is_success else None
        except (httpx.HTTPError, ValidationError, ValueError):
            return None

    async def publish(self, utterance: VoiceUtterance) -> bool:
        return await self._post("/api/v1/triggers", utterance.model_dump(mode="json"))

    async def note(self, line: TranscriptLine) -> bool:
        return await self._post("/api/v1/transcripts/lines", line.model_dump(mode="json"))

    async def activity(self, now: RoomActivity) -> bool:
        return await self._post("/api/v1/voice/activity", now.model_dump(mode="json"))

    async def command(self, command: Command) -> bool:
        if command == "mute":
            return await self._post("/api/v1/voice/listening", {"on": False})
        return await self._post("/api/v1/stop", None)

    async def _post(self, path: str, body: dict[str, object] | None) -> bool:
        try:
            response = await self._http.post(f"{self._url}{path}", json=body, headers=self._headers)
        except httpx.HTTPError as err:
            logger.warning("couldn't reach the agent (%s)", type(err).__name__)
            return False
        if not response.is_success:
            logger.warning("the agent refused %s (%s)", path, response.status_code)
        return response.is_success
