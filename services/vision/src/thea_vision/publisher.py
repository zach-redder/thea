"""Tells the agent what changed (POST /api/v1/triggers). Labels, never pictures."""

from __future__ import annotations

import logging

import httpx

from thea_contracts import VisionEvent

logger = logging.getLogger(__name__)


class AgentLink:
    def __init__(self, base_url: str, token: str | None, http: httpx.AsyncClient) -> None:
        self._url = f"{base_url.rstrip('/')}/api/v1/triggers"
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._http = http

    async def tell(self, event: VisionEvent) -> None:
        try:
            response = await self._http.post(self._url, json=event.model_dump(mode="json"), headers=self._headers)
        except httpx.HTTPError as err:
            logger.warning("couldn't reach the agent (%s)", type(err).__name__)
            return
        if not response.is_success:
            logger.warning("the agent refused what was seen (%s)", response.status_code)
