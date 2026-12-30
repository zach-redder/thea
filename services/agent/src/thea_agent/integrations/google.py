"""One signed-in call to a Google API, shared by Gmail, Drive, Contacts and YouTube."""

from __future__ import annotations

from typing import Any

import httpx

from thea_agent.integrations.google_calendar import Tokens
from thea_agent.integrations.http import call, call_text


class GoogleApi:
    def __init__(self, integration: str, label: str, tokens: Tokens, http: httpx.AsyncClient) -> None:
        self._integration = integration
        self._label = label
        self._tokens = tokens
        self._http = http
        self._denied = (
            f"Google refused that: the {label} API may be off for the project, "
            "or Zach may need to reconnect it in Settings."
        )

    async def _headers(self, extra: dict[str, str] | None) -> dict[str, str]:
        return {"Authorization": f"Bearer {await self._tokens.access_token(self._integration)}", **(extra or {})}

    async def send(self, method: str, url: str, *, headers: dict[str, str] | None = None, **kwargs: Any) -> Any:
        signed = await self._headers(headers)
        return await call(self._http, self._label, method, url, denied=self._denied, headers=signed, **kwargs)

    async def text(self, url: str, **kwargs: Any) -> str:
        signed = await self._headers(None)
        return await call_text(self._http, self._label, url, denied=self._denied, headers=signed, **kwargs)
