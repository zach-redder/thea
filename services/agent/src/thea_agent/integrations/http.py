"""One call to an outside service, with every failure turned into a plain sentence.

Never passes on the provider's own error text: it can echo a key, and anyone could have written it.
"""

from __future__ import annotations

from typing import Any

import httpx

from thea_agent.tools.registry import ToolFailure

TIMEOUT_S = 10.0


class Refused(ToolFailure):
    """The service said no to this key or this item (401, 403, 404)."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


async def _send(
    http: httpx.AsyncClient, service: str, method: str, url: str, denied: str | None, **kwargs: Any
) -> httpx.Response:
    try:
        response = await http.request(method, url, timeout=TIMEOUT_S, **kwargs)
    except httpx.HTTPError as err:
        raise ToolFailure(f"{service} didn't answer.") from err
    code = response.status_code
    if code in (401, 403):
        raise Refused(denied or f"{service} refused; the key may have expired or lack access.", code)
    if code == 404:
        raise Refused(f"{service} couldn't find that, or the key can't see it.", code)
    if code == 429:
        raise ToolFailure(f"{service} says that's too many requests for now.")
    if code >= 300:
        raise ToolFailure(f"That didn't work: {service} returned {code}.")
    return response


async def call(
    http: httpx.AsyncClient, service: str, method: str, url: str, *, denied: str | None = None, **kwargs: Any
) -> Any:
    """The JSON answer, or {} for an empty one. `denied` replaces the sentence for 401 and 403."""
    response = await _send(http, service, method, url, denied, **kwargs)
    try:
        return response.json() if response.content else {}
    except ValueError as err:
        raise ToolFailure(f"{service} sent back something unreadable.") from err


async def call_text(
    http: httpx.AsyncClient, service: str, url: str, *, method: str = "GET", denied: str | None = None, **kwargs: Any
) -> str:
    # Always UTF-8: the charset in the answer can come from whoever made the file.
    return (await _send(http, service, method, url, denied, **kwargs)).content.decode("utf-8", errors="replace")
