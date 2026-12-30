"""Web search and page reading: only pages she was shown, never a private address. No network."""

import asyncio
import gzip
import time
from typing import Any

import httpx
import pytest
from connector_fakes import CTX, FakeService, by_name

from thea_agent.integrations.web import PageReader, WebSearch, decode_text, html_to_text, web_tools
from thea_agent.tools.registry import ToolFailure

PUBLIC = "93.184.216.34"
RESULTS = {
    "web": {
        "results": [
            {
                "title": "Kettle <strong>review</strong>",
                "url": "https://example.com/kettle",
                "description": "Good &amp; fast",
            },
            {"title": "Odd", "url": "ftp://example.com/x", "description": "not a web page"},
        ]
    }
}


class Links:
    """The pages this conversation may open."""

    def __init__(self, said: str = "") -> None:
        self.shown: set[str] = set()
        self.said = said

    async def add(self, session_id: int, urls: list[str]) -> None:
        self.shown.update(urls)

    async def allowed(self, session_id: int, url: str) -> bool:
        return url in self.shown or url in self.said.split()


def reader(handle: Any, ips: dict[str, list[str]] | None = None) -> PageReader:
    async def resolve(host: str) -> list[str]:
        return (ips or {}).get(host, [PUBLIC])

    return PageReader(httpx.MockTransport(handle), resolve=resolve)


def page(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, html="<title>Kettles</title><script>bad()</script><p>Boils <b>fast</b>.</p>")


async def test_search_then_read() -> None:
    brave, links, seen = FakeService({"GET /res/v1/web/search": RESULTS}), Links(), []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return page(request)

    tools = by_name(web_tools(WebSearch("k", brave.http), reader(handle), links))
    found = await tools["web_search"].handler({"query": "best kettle"}, CTX)
    assert brave.seen[0].headers["X-Subscription-Token"] == "k" and brave.seen[0].url.params["q"] == "best kettle"
    assert "Kettle review" in found and "Good & fast" in found and "ftp://" not in found

    text = await tools["read_web_page"].handler({"url": "https://example.com/kettle"}, CTX)
    assert "Kettles" in text and "Boils fast." in text and "bad()" not in text
    # Connected to the address that was checked, with the real name for TLS and routing.
    assert seen[0].url.host == PUBLIC and seen[0].headers["Host"] == "example.com"
    assert seen[0].extensions["sni_hostname"] == "example.com"


async def test_a_page_nobody_showed_her_is_refused_without_a_request() -> None:
    """Injected text can't make her fetch attacker.example/?secret=..., which would leak what she knows."""

    def handle(request: httpx.Request) -> httpx.Response:
        raise AssertionError("must not be fetched")

    tools = by_name(web_tools(WebSearch("k", FakeService({}).http), reader(handle), Links()))
    with pytest.raises(ToolFailure, match="search results"):
        await tools["read_web_page"].handler({"url": "https://attacker.example/?secret=1"}, CTX)


async def test_a_link_zach_sent_can_be_read_without_a_search_key() -> None:
    link = "https://example.com/his"
    tools = by_name(web_tools(WebSearch(None, FakeService({}).http), reader(page), Links(f"read {link} please")))
    assert not tools["web_search"].is_available() and tools["read_web_page"].is_available()
    assert "Boils" in await tools["read_web_page"].handler({"url": link}, CTX)


@pytest.mark.parametrize(
    "ip", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "100.64.0.1", "::1", "::ffff:10.0.0.1"]
)
async def test_private_addresses_are_never_reached(ip: str) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise AssertionError("must not be fetched")

    with pytest.raises(ToolFailure, match="public"):
        await reader(handle, {"sneaky.example": [PUBLIC, ip]}).read("https://sneaky.example/")


async def test_a_redirect_to_a_private_address_is_refused() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://router.lan/admin"})

    with pytest.raises(ToolFailure, match="public"):
        await reader(handle, {"router.lan": ["192.168.1.1"]}).read("https://example.com/")


async def test_redirect_loops_end_and_other_ports_schemes_and_files_are_refused() -> None:
    def loop(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "/again"})

    with pytest.raises(ToolFailure, match="redirect"):
        await reader(loop).read("https://example.com/")
    for bad in ("https://example.com:6379/", "file:///etc/passwd", "https://user:pw@example.com/"):
        with pytest.raises(ToolFailure):
            await reader(page).read(bad)
    with pytest.raises(ToolFailure, match="isn't a page"):
        await reader(lambda r: httpx.Response(200, content=b"x", headers={"content-type": "image/png"})).read(
            "https://example.com/a.png"
        )


async def test_a_huge_page_is_cut_off_while_downloading() -> None:
    sent = 0

    async def body() -> Any:
        nonlocal sent
        for _ in range(1000):
            sent += 100_000
            yield b"a" * 100_000

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body(), headers={"content-type": "text/plain"})

    await reader(handle).read("https://example.com/")
    assert sent < 5_000_000


def test_html_keeps_words_and_paragraphs() -> None:
    assert html_to_text("<nav>menu</nav><h1>A</h1><p>b&nbsp;c</p><style>x{}</style><li>d</li>") == ("", "A\nb c\nd")


async def test_a_compressed_page_is_refused_rather_than_unpacked() -> None:
    """2 MB of gzip can unpack to gigabytes before any size check sees it."""
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        bomb = gzip.compress(b"a" * 50_000_000)
        return httpx.Response(200, content=bomb, headers={"content-type": "text/html", "content-encoding": "gzip"})

    with pytest.raises(ToolFailure, match="compressed"):
        await reader(handle).read("https://example.com/")
    assert seen[0].headers["Accept-Encoding"] == "identity"


def test_a_flood_of_unclosed_tags_parses_quickly() -> None:
    started = time.perf_counter()
    html_to_text("<nav>" * 40_000 + "</svg>" * 40_000)
    assert time.perf_counter() - started < 2


async def test_two_sites_on_one_address_never_share_a_connection() -> None:
    """The certificate is checked per connection, so reusing one would skip the check for the second name."""
    connections = 0

    async def serve(incoming: asyncio.StreamReader, outgoing: asyncio.StreamWriter) -> None:
        nonlocal connections
        connections += 1
        while (await incoming.readline()).strip():  # one request, then keep the connection open
            pass
        outgoing.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nhi")
        await outgoing.drain()
        await incoming.read()
        outgoing.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    http = PageReader().http
    for host in ("a.example", "b.example"):
        await http.get(f"http://127.0.0.1:{port}/", headers={"Host": host})
    server.close()
    assert connections == 2


def test_only_real_web_charsets_are_used() -> None:
    """The sender names the charset, and Python has codecs (punycode) that take minutes on a hostile page."""
    assert decode_text("héllo".encode("windows-1252"), "Windows-1252") == "héllo"
    assert decode_text("日本".encode("shift_jis"), "shift_jis") == "日本"
    started = time.perf_counter()
    for charset in ("punycode", "idna", "unicode_escape", "utf-7", "made-up", None):
        assert decode_text(b"a\\x41-" * 50_000, charset).startswith("a\\x41-")
    assert time.perf_counter() - started < 1
