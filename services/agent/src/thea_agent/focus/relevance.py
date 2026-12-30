"""Whether a page or program belongs to a task, as far as that's plain without asking a model.

True: leave it. False: it's in the way. None: it depends on what he's doing, so the model looks (session.py).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from urllib.parse import parse_qsl, urlencode, urlsplit

BROWSERS = frozenset({"comet", "chrome", "msedge", "brave", "firefox", "opera", "vivaldi", "arc", "zen", "chromium"})

# Work gets done in these, or they're how one gets anywhere. Matched with everything under them.
_TOOLS = (
    "docs.google.com",
    "drive.google.com",
    "calendar.google.com",
    "mail.google.com",
    "claude.ai",
    "chatgpt.com",
    "gemini.google.com",
    "perplexity.ai",
    "github.com",
    "stackoverflow.com",
    "translate.google.com",
)
_SEARCH = ("google.com/search", "bing.com/search", "duckduckgo.com", "search.brave.com", "google.com")
_SIGN_IN = re.compile(
    r"(?:^|[/.\-_])(?:log-?in|sign-?in|sign-?up|oauth2?|authorize|sso|checkout|2fa|mfa)(?:$|[/?.\-_])"
)
# Nothing but passing time, whatever page of it.
_PASTIMES = (
    "tiktok.com",
    "netflix.com",
    "twitch.tv",
    "disneyplus.com",
    "hulu.com",
    "primevideo.com",
    "max.com",
    "crunchyroll.com",
    "instagram.com",
    "facebook.com",
    "9gag.com",
)
# Sites with useful pages whose front page is a feed.
_FEEDS = {
    "youtube.com": re.compile(r"^/?$|^/(?:shorts|feed|gaming|trending)\b"),
    "reddit.com": re.compile(r"^/?$|^/(?:r/(?:all|popular)|best|hot|new|top)\b"),
    "x.com": re.compile(r"^/?$|^/(?:home|explore|notifications)\b"),
    "twitter.com": re.compile(r"^/?$|^/(?:home|explore|notifications)\b"),
    "linkedin.com": re.compile(r"^/?$|^/feed\b"),
}
_TRACKING = re.compile(r"^(?:utm_.*|fbclid|gclid|si|t|feature|ref|ref_src|pp|ab_channel|list|index)$")
_PROGRAMS = frozenset(
    "code cursor windsurf devenv idea64 pycharm64 webstorm64 rider64 studio64 sublime_text zed notepad notepad++ "
    "winword excel powerpnt outlook olk onenote explorer windowsterminal cmd powershell pwsh conhost obsidian notion "
    "figma photoshop illustrator blender acrobat acrord32 spotify calculatorapp systemsettings snippingtool taskmgr "
    "thea thea-desktop claude chatgpt githubdesktop applicationframehost searchhost shellexperiencehost".split()
)


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.").removeprefix("m.")


def _under(host: str, site: str) -> bool:
    return host == site or host.endswith("." + site)


def site_of(url: str) -> str:
    return _host(url)


def page_key(url: str) -> str:
    """The same for the same page, however he got there."""
    parts = urlsplit(url)
    kept = sorted((k, v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k))
    return _host(url) + parts.path.rstrip("/") + (f"?{urlencode(kept)}" if kept else "")


def _about(name: str, tasks: Sequence[str]) -> bool:
    """Whether a task mentions it by name."""
    return any(re.search(rf"(?<!\w){re.escape(name.casefold())}(?!\w)", t.casefold()) for t in tasks)


def page_at_once(url: str, title: str, tasks: Sequence[str]) -> bool | None:
    parts = urlsplit(url)
    host = _host(url)
    if parts.scheme not in ("http", "https") or host in ("localhost", "127.0.0.1", "") or host.endswith(".ts.net"):
        return True
    if any(_under(host, tool) for tool in _TOOLS) or _SIGN_IN.search(f"{host}{parts.path}".casefold()):
        return True
    if any((host + parts.path).rstrip("/") == s for s in _SEARCH):
        return True
    site = next((s for s in (*_PASTIMES, *_FEEDS) if _under(host, s)), None)
    if site is None or _about(site.split(".")[0], tasks):
        return None
    return False if site in _PASTIMES or _FEEDS[site].search(parts.path) else None


def program_of(app: str) -> str:
    return app.casefold().removesuffix(".exe")


def app_at_once(app: str, title: str, game: bool, tasks: Sequence[str]) -> bool | None:
    if game:
        return None if _about(title, tasks) else False
    return True if program_of(app) in _PROGRAMS else None


_NOT_THE_WORK = frozenset(
    "explorer windowsterminal cmd conhost spotify systemsettings snippingtool taskmgr thea thea-desktop claude "
    "applicationframehost searchhost shellexperiencehost".split()
)


def worth_opening(kind: str, target: str) -> bool:
    """Whether something a session was spent in is a thing to have open next time, not a way of getting there."""
    if kind == "app":
        return program_of(target) not in _NOT_THE_WORK | BROWSERS
    parts = urlsplit(target)
    if parts.scheme == "file":
        return True
    host = _host(target)
    if parts.scheme != "https" or host in ("localhost", "127.0.0.1", "") or host.endswith(".ts.net"):
        return False
    if _SIGN_IN.search(f"{host}{parts.path}".casefold()):
        return False
    return not any((host + parts.path).rstrip("/") == s for s in _SEARCH)


# As far as an address and a title give it away. The desktop app keeps the same out of pictures (windows.rs).
_PRIVATE = (
    "paypal|venmo|zelle|coinbase|robinhood|fidelity|password|passkey|checkout|payment|turbotax|mychart|authenticator"
    "|bitwarden|keepass|credential"
)
_PRIVATE_HOST = re.compile(f"bank|{_PRIVATE}")
_PRIVATE_TITLE = re.compile(
    rf"\b(?:bank(?:s|ing)?|credit union|cash app|sign ?in|log ?in|patients?|social security)\b|{_PRIVATE}"
)


def may_read(url: str, title: str) -> bool:
    """Whether what's on a page is for her: not money, health, keys, or THEA herself."""
    parts = urlsplit(url)
    host = _host(url)
    if parts.scheme not in ("http", "https") or host in ("localhost", "127.0.0.1", "") or host.endswith(".ts.net"):
        return False
    where = f"{host}{parts.path}".casefold()
    return not _SIGN_IN.search(where) and not _PRIVATE_HOST.search(host) and not _PRIVATE_TITLE.search(title.casefold())
