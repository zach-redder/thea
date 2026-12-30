"""The real encryption and signing, against a stand-in for the push service."""

import base64
from typing import Any

import aiohttp
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from thea_agent.channels.push import Device, Gone, PushFailed, VapidKeys, send_web_push


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def point(key: ec.EllipticCurvePrivateKey) -> str:
    return b64(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


class Reply:
    def __init__(self, status: int) -> None:
        self.status, self.reason, self.headers = status, "", {}  # type: ignore[var-annotated]

    async def text(self) -> str:
        return ""


@pytest.mark.parametrize(("status", "error"), [(201, None), (410, Gone), (404, Gone), (500, PushFailed)])
async def test_messages_are_encrypted_and_errors_sorted(
    monkeypatch: pytest.MonkeyPatch, status: int, error: type[Exception] | None
) -> None:
    server, device = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    keys = VapidKeys(
        point(server), b64(server.private_numbers().private_value.to_bytes(32, "big")), "https://t.example"
    )
    posts: list[dict[str, Any]] = []

    async def post(self: Any, url: str, **kwargs: Any) -> Reply:
        posts.append({"url": url, **kwargs})
        return Reply(status)

    monkeypatch.setattr(aiohttp.ClientSession, "post", post)
    target = Device("https://web.push.apple.com/abc", point(device), b64(b"s" * 16), None)
    if error:
        with pytest.raises(error):
            await send_web_push(target, "needs your OK", keys, 60)
    else:
        await send_web_push(target, "needs your OK", keys, 60)
    [sent] = posts
    headers = {k.lower(): str(v) for k, v in sent["headers"].items()}
    assert headers["ttl"] == "60" and headers["urgency"] == "high" and headers["authorization"].startswith("vapid ")
    assert b"needs your OK" not in sent["data"]


async def test_the_push_services_certificates_are_known_without_windows_help(monkeypatch: pytest.MonkeyPatch) -> None:
    """Python on Windows only sees the roots Windows has already fetched, and Apple's wasn't one of them."""
    trusted: list[int] = []

    async def post(self: Any, url: str, **kwargs: Any) -> Reply:
        trusted.append(self.connector._ssl.cert_store_stats()["x509_ca"])
        return Reply(201)

    monkeypatch.setattr(aiohttp.ClientSession, "post", post)
    server, device = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    keys = VapidKeys(
        point(server), b64(server.private_numbers().private_value.to_bytes(32, "big")), "https://t.example"
    )
    await send_web_push(Device("https://web.push.apple.com/abc", point(device), b64(b"s" * 16), None), "x", keys, 60)
    assert trusted[0] > 50
