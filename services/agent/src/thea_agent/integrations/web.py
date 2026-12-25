"""Web search (Brave) and page reading.

Page reading is the one tool that fetches an address the model chose, so it has two guards:
- only pages from her search results or from Zach's own messages. Otherwise text hidden in an email or
  a page could have her open attacker.example/?q=<something private>, which needs no approval;
- only public addresses. The host is resolved once, every address is checked, and the connection goes
  to a checked address, so a name can't turn into the router or the database between check and use.
"""

from __future__ import annotations

import asyncio
import html
import re
import socket
from collections import Counter
from collections.abc import Awaitable, Callable
from html.parser import HTMLParser
from ipaddress import IPv4Address, IPv6Address, IPv6Network, ip_address
from typing import Any, Protocol

import httpx

from thea_agent.integrations.http import TIMEOUT_S, call
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.link_store import LinkStore
from thea_db.session_store import SessionStore

SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"
GROUP = "web_search"
RESULTS = 8
MAX_REDIRECTS = 5
_CHARSET = re.compile(
    r"utf-8|us-ascii|iso-8859-([1-9]|1[013-6])|windows-125[0-8]|koi8-[ru]|shift-jis|euc-(jp|kr)|iso-2022-jp|gb2312|gbk|gb18030|big5"
)
MAX_BYTES = 500_000  # she sees at most 8,000 characters of it
READABLE = ("text/html", "application/xhtml+xml", "text/plain", "text/markdown", "application/json")
FRESHNESS = {"day": "pd", "week": "pw", "month": "pm", "year": "py"}
_GLOBAL_V6 = IPv6Network("2000::/3")

Resolve = Callable[[str], Awaitable[list[str]]]


class Links(Protocol):
    async def add(self, session_id: int, urls: list[str]) -> None: ...
    async def allowed(self, session_id: int, url: str) -> bool: ...


_LINK = re.compile(r"(?<![\w-])(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/[^\s<>\"']*)?", re.IGNORECASE)


def _typed_links(text: str) -> set[str]:
    """Addresses in a message Zach wrote. A bare "example.com/x" may be opened with either scheme."""
    found = set()
    for match in _LINK.findall(text):
        link = match.rstrip(".,;:!?)]}")
        found |= {link} if "://" in link else {f"https://{link}", f"http://{link}"}
    return found


class SessionLinks:
    """What this conversation may open: its own search results, and links Zach typed."""

    def __init__(self, shown: LinkStore, turns: SessionStore) -> None:
        self._shown = shown
        self._turns = turns

    async def add(self, session_id: int, urls: list[str]) -> None:
        await self._shown.add(session_id, urls)

    async def allowed(self, session_id: int, url: str) -> bool:
        if await self._shown.has(session_id, url):
            return True
        turns = await self._turns.get_turns(session_id) or []
        return any(url in _typed_links(t.content) for t in turns if t.role == "user")


def _plain(text: object) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", str(text or "")[:1000])).strip()


class WebSearch:
    def __init__(self, key: str | None, http: httpx.AsyncClient) -> None:
        self._key = key
        self._http = http

    @property
    def configured(self) -> bool:
        return bool(self._key)

    async def search(self, query: str, freshness: str | None = None) -> list[dict[str, str]]:
        params: dict[str, str | int] = {"q": query, "count": RESULTS}
        if freshness:
            params["freshness"] = FRESHNESS[freshness]
        headers = {"X-Subscription-Token": self._key or "", "Accept": "application/json"}
        data = await call(self._http, "Web search", "GET", SEARCH_URL, params=params, headers=headers)
        return [
            {
                "title": _plain(r.get("title")),
                "url": str(r["url"]),
                "about": _plain(r.get("description")),
                "age": _plain(r.get("age")),
            }
            for r in (data.get("web") or {}).get("results") or []
            if str(r.get("url", "")).startswith(("https://", "http://"))
        ]


class _Text(HTMLParser):
    SKIP = frozenset({"script", "style", "noscript", "template", "svg", "nav", "footer", "iframe"})
    BREAK = frozenset({"p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "pre"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title: list[str] = []
        self.parts: list[str] = []
        self._skipping: list[str] = []
        self._open: Counter[str] = Counter()  # what is in _skipping, without searching it
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self._skipping.append(tag)
            self._open[tag] += 1
        elif tag == "title" and not self._skipping:
            self._in_title = True
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._open[tag]:
            inner = ""
            while inner != tag:  # an unclosed inner tag ends with its parent
                inner = self._skipping.pop()
                self._open[inner] -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skipping:
            return
        if self._in_title:
            self.title.append(data)
        else:
            self.parts.append(data)


def html_to_text(source: str) -> tuple[str, str]:
    """(title, readable text): scripts, styles and menus dropped, one line per block."""
    parser = _Text()
    parser.feed(source)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).split("\n"))
    return " ".join("".join(parser.title).split()), "\n".join(line for line in lines if line)


async def resolve_host(host: str) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in found]


def _is_public(address: str) -> bool:
    ip: IPv4Address | IPv6Address = ip_address(address.split("%")[0])
    if isinstance(ip, IPv6Address):
        # Mapped, NAT64, 6to4 and Teredo addresses can all carry a private IPv4 address inside.
        if ip not in _GLOBAL_V6 or ip.sixtofour is not None or ip.teredo is not None:
            return False
    return ip.is_global and not ip.is_multicast


class PageReader:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, *, resolve: Resolve = resolve_host) -> None:
        # Its own client, and never a reused connection: connections are pooled by address, and the
        # certificate is only checked when one opens, so a second site on the same address would go unchecked.
        transport = transport or httpx.AsyncHTTPTransport(limits=httpx.Limits(max_keepalive_connections=0))
        self.http = httpx.AsyncClient(transport=transport, trust_env=False)
        self._resolve = resolve

    async def _public_address(self, host: str) -> str:
        try:
            addresses = await self._resolve(host)
            public = bool(addresses) and all(_is_public(a) for a in addresses)
        except (OSError, ValueError, UnicodeError) as err:
            raise ToolFailure("That site couldn't be found.") from err
        if not public:
            raise ToolFailure("That address isn't on the public internet, so she won't open it.")
        return addresses[0]

    async def read(self, address: str) -> tuple[str, str]:
        """(title, text) of a public web page."""
        try:
            url = httpx.URL(address)
            for _ in range(MAX_REDIRECTS + 1):
                step = await self._fetch(url)
                if not isinstance(step, httpx.URL):
                    return step
                url = step
        except httpx.InvalidURL as err:
            raise ToolFailure("That isn't a web address.") from err
        except httpx.HTTPError as err:
            raise ToolFailure("That page didn't load.") from err
        raise ToolFailure("That page keeps redirecting.")

    async def _fetch(self, url: httpx.URL) -> httpx.URL | tuple[str, str]:
        # httpx reports a default port as None, so any port here is an unusual one.
        if url.scheme not in ("http", "https") or not url.host or url.port is not None or url.userinfo:
            raise ToolFailure("Only ordinary web addresses can be read.")
        ip = await self._public_address(url.host)
        request = self.http.build_request(
            "GET",
            url.copy_with(host=ip),
            headers={
                "Host": url.netloc.decode(),
                "User-Agent": "Mozilla/5.0 (compatible; page-reader)",
                "Accept-Encoding": "identity",  # a small compressed page can unpack to gigabytes
            },
            timeout=TIMEOUT_S,
            extensions={"sni_hostname": url.raw_host.decode()},  # TLS still verifies the real name
        )
        response = await self.http.send(request, stream=True, follow_redirects=False)
        try:
            if response.is_redirect:
                return url.join(response.headers["location"])
            if response.status_code >= 400:
                raise ToolFailure(f"That page returned an error ({response.status_code}).")
            kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if kind not in READABLE:
                raise ToolFailure("That isn't a page she can read as text.")
            if response.headers.get("content-encoding", "identity").strip().lower() != "identity":
                raise ToolFailure("That site only sends compressed pages, which she doesn't open.")
            body = bytearray()
            async for chunk in response.aiter_bytes():  # nothing to unpack: see above
                body += chunk
                if len(body) >= MAX_BYTES:
                    break
        finally:
            await response.aclose()
            self.http.cookies.clear()  # no site gets to recognize the next visit
        text = decode_text(bytes(body[:MAX_BYTES]), response.charset_encoding)
        # In a thread: a hostile page must not hold up everything else while it's parsed.
        return await asyncio.to_thread(html_to_text, text) if "html" in kind else ("", text)


def decode_text(raw: bytes, charset: str | None) -> str:
    """Text in the charset its sender names, if that's a real one; otherwise UTF-8.

    Only these: Python also has codecs, such as punycode, that a hostile sender can make run for minutes.
    """
    name = (charset or "").strip().lower().replace("_", "-")
    return raw.decode(name if _CHARSET.fullmatch(name) else "utf-8", errors="replace")


SEARCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "minLength": 1, "maxLength": 400},
        "freshness": {"type": "string", "enum": list(FRESHNESS), "description": "Only results from the last..."},
    },
    "required": ["query"],
}
READ_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"url": {"type": "string", "maxLength": 2000, "description": "Exactly as shown or as Zach sent it"}},
    "required": ["url"],
}


def web_tools(search: WebSearch, reader: PageReader, links: Links) -> list[ToolSpec]:
    async def find(args: dict[str, Any], ctx: ToolContext) -> str:
        results = await search.search(str(args["query"]), args.get("freshness"))
        if not results:
            return "No results."
        await links.add(ctx.session_id, [r["url"] for r in results])
        return "\n".join(
            f"- {r['title']}{' (' + r['age'] + ')' if r['age'] else ''}\n  {r['url']}\n  {r['about']}" for r in results
        )

    async def read(args: dict[str, Any], ctx: ToolContext) -> str:
        url = str(args["url"])
        if not await links.allowed(ctx.session_id, url):
            raise ToolFailure(
                "She can only open pages from her search results or links Zach sent. Search for it first."
            )
        title, text = await reader.read(url)
        return (f"{title}\n\n{text}" if title else text) or "The page has no readable text."

    return [
        ToolSpec(
            name="web_search",
            outside=True,
            group=GROUP,
            description=(
                "Search the web. Use for anything current or outside what you know: news, prices, opening hours, "
                "releases. Keep Zach's private details out of the query."
            ),
            input_schema=SEARCH_SCHEMA,
            handler=find,
            activity="Searching the web",
            is_available=lambda: search.configured,
        ),
        ToolSpec(
            name="read_web_page",
            outside=True,
            group=GROUP,
            description="Read a web page as text: one from your search results, or a link Zach sent.",
            input_schema=READ_SCHEMA,
            handler=read,
            activity="Reading a page",
        ),
    ]
