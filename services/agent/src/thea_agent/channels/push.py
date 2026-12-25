"""Web Push: how THEA reaches a phone or browser that isn't open (docs/integrations.md#phone).

Messages are encrypted for the one device, so the vendor's push service (Apple, Google, Mozilla,
Microsoft) only sees that something was sent. Those services are also the only addresses ever
called: a subscription comes from a client, and must not be able to point THEA at the home network.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

import aiohttp
from pywebpush import WebPushException, webpush_async
from sqlalchemy.orm import Session, sessionmaker

from thea_db.control_store import ControlStore, PendingApproval
from thea_db.db import transaction
from thea_db.repositories import push_repo
from thea_db.repositories.push_repo import Device

logger = logging.getLogger(__name__)

__all__ = ["Device", "Gone", "Note", "Notifier", "PushFailed", "VapidKeys", "is_push_service", "send_web_push"]

SEND_TIMEOUT_S = 10.0
MAX_BODY_CHARS = 160
# Long enough to answer on the screen he's already looking at, so the phone stays quiet.
NUDGE_AFTER_S = 6.0
TEST_TTL_S = 60

_HOSTS = {"fcm.googleapis.com", "updates.push.services.mozilla.com"}
_DOMAINS = (".push.apple.com", ".notify.windows.com")


class Gone(Exception):
    """The device unsubscribed or was wiped; its address is dead for good."""


class PushFailed(Exception):
    """The push service didn't take the message this time."""


@dataclass(frozen=True)
class VapidKeys:
    public: str
    private: str
    subject: str  # who's sending: a mailto: or https: address, required by the push services


@dataclass(frozen=True)
class Note:
    title: str
    body: str
    url: str = "/"  # the page a tap opens
    tag: str = "thea"  # a newer note with the same tag replaces the older one


SendPush = Callable[[Device, str, VapidKeys, int], Awaitable[None]]


def is_push_service(endpoint: str) -> bool:
    try:
        url = urlsplit(endpoint)
        host, port = url.hostname or "", url.port
    except ValueError:
        return False
    if url.scheme != "https" or port is not None or "@" in url.netloc:
        return False
    return host in _HOSTS or host.endswith(_DOMAINS)


async def send_web_push(device: Device, data: str, keys: VapidKeys, ttl: int) -> None:
    try:
        await webpush_async(
            {"endpoint": device.endpoint, "keys": {"p256dh": device.p256dh, "auth": device.auth}},
            data=data,
            vapid_private_key=keys.private,
            vapid_claims={"sub": keys.subject},
            headers={"Urgency": "high"},
            ttl=ttl,
            timeout=aiohttp.ClientTimeout(total=SEND_TIMEOUT_S),
        )
    except WebPushException as err:
        if err.status_code in (404, 410):
            raise Gone from err
        raise PushFailed(str(err.status_code)) from err
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise PushFailed(type(err).__name__) from err


class Notifier:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        keys: VapidKeys | None,
        *,
        send: SendPush = send_web_push,
        desktop: Callable[[str, str, str], Awaitable[bool]] | None = None,
    ) -> None:
        self._desktop = desktop  # shows it on the PC too, while the app is open there
        self._factory = session_factory
        self._keys = keys
        self._send = send

    @property
    def public_key(self) -> str | None:
        return self._keys.public if self._keys else None

    async def subscribe(self, device: Device, *, at: datetime) -> None:
        def write() -> None:
            with transaction(self._factory) as session:
                push_repo.save(session, device, at=at)

        await asyncio.to_thread(write)

    async def unsubscribe(self, endpoint: str) -> None:
        def write() -> None:
            with transaction(self._factory) as session:
                push_repo.remove(session, endpoint)

        await asyncio.to_thread(write)

    async def notify(self, note: Note, *, ttl_s: int) -> int:
        """Send to every device; how many took it. A device that's gone is forgotten."""
        shown = int(self._desktop is not None and await self._desktop(note.title, note.body, note.tag))
        keys = self._keys
        if keys is None:
            return shown

        def read() -> list[Device]:
            with transaction(self._factory) as session:
                return push_repo.devices(session)

        body = " ".join(note.body.split())
        if len(body) > MAX_BODY_CHARS:
            body = body[: MAX_BODY_CHARS - 1].rstrip() + "…"
        data = json.dumps({**asdict(note), "body": body})

        async def one(device: Device) -> bool:
            try:
                await self._send(device, data, keys, ttl_s)
            except Gone:
                await self.unsubscribe(device.endpoint)
                return False
            except PushFailed as err:  # never the address: whoever has it can reach the device
                logger.warning("push to %s failed (%s)", device.name or "a device", err)
                return False
            return True

        return shown + sum(await asyncio.gather(*(one(d) for d in await asyncio.to_thread(read))))

    async def nudge(self, approval: PendingApproval, control: ControlStore, *, after_s: float = NUDGE_AFTER_S) -> None:
        """Buzz for an approval that's still waiting after a moment."""
        await asyncio.sleep(after_s)
        if await control.decision(approval.id) is not None:
            return
        left = int((approval.expires_at - datetime.now(UTC)).total_seconds())
        if left <= 0:
            return
        note = Note("THEA needs your OK", approval.summary, tag=f"approval-{approval.id}")
        await self.notify(note, ttl_s=left)
