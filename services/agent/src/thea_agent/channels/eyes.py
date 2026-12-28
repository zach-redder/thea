"""The camera in the room: the agent's side of services/vision (ADR 0035)."""

from __future__ import annotations

import httpx

from thea_contracts import EyesCommand, EyesStatus, Still

TIMEOUT_S = 6.0  # opening a webcam takes a second or two
OFFLINE = "The camera service isn't running."


class EyesUnavailable(Exception):
    """The message is safe to show."""


class EyesClient:
    def __init__(self, base_url: str, token: str | None, http: httpx.AsyncClient) -> None:
        self._url = f"{base_url.rstrip('/')}/api/v1"
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._http = http

    async def watch(self, on: bool) -> EyesStatus:
        """Has to be said again every minute; without it the camera goes off."""
        response = await self._post("eyes", EyesCommand(watch=on).model_dump(mode="json"))
        if not response.is_success:
            raise EyesUnavailable("The camera service refused.")
        return EyesStatus.model_validate(response.json())

    async def look(self) -> Still | None:
        """One picture of the one person who's there, or None."""
        response = await self._post("look", None)
        return Still.model_validate(response.json()) if response.is_success else None

    async def _post(self, path: str, body: dict[str, object] | None) -> httpx.Response:
        try:
            return await self._http.post(f"{self._url}/{path}", json=body, headers=self._headers, timeout=TIMEOUT_S)
        except httpx.HTTPError as err:
            raise EyesUnavailable(OFFLINE) from err
