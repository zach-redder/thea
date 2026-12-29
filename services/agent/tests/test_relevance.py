"""What's decided about a page or program without asking a model."""

import pytest

from thea_agent.focus.relevance import app_at_once, page_at_once, page_key

WRITING = ["Write the introduction"]


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/",
        "https://www.youtube.com/shorts/abc",
        "https://youtube.com/feed/subscriptions",
        "https://www.reddit.com/",
        "https://www.reddit.com/r/all/",
        "https://x.com/home",
        "https://www.instagram.com/",
        "https://www.tiktok.com/@someone/video/1",
        "https://www.netflix.com/watch/123",
        "https://www.twitch.tv/somebody",
    ],
)
def test_feeds_and_streaming_are_off_at_once(url: str) -> None:
    assert page_at_once(url, "Something", WRITING) is False


@pytest.mark.parametrize(
    "url",
    [
        "",
        "chrome://newtab/",
        "chrome-extension://abc/focus.html",
        "about:blank",
        "file:///C:/notes.pdf",
        "http://localhost:3000/tasks",
        "http://127.0.0.1:8000/docs",
        "https://www.google.com/search?q=cats",
        "https://duckduckgo.com/?q=cats",
        "https://docs.google.com/document/d/1/edit",
        "https://claude.ai/new",
        "https://accounts.google.com/signin/v2",
        "https://example.com/login?next=/",
    ],
)
def test_tools_searches_and_signing_in_stay(url: str) -> None:
    assert page_at_once(url, "Something", WRITING) is True


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=abc",
        "https://www.youtube.com/results?search_query=x",
        "https://www.reddit.com/r/writing/comments/1/how/",
        "https://en.wikipedia.org/wiki/Kite",
        "https://notyoutube.com/",
    ],
)
def test_the_rest_depends_on_the_task(url: str) -> None:
    assert page_at_once(url, "Something", WRITING) is None


def test_a_site_the_task_is_about_isnt_off_by_itself() -> None:
    assert page_at_once("https://www.youtube.com/", "YouTube", ["Upload the YouTube video"]) is None
    assert page_at_once("https://x.com/home", "Home / X", ["Fix the exit code"]) is False  # no x in there


def test_a_page_is_the_same_page_whatever_is_tracked_in_its_address() -> None:
    key = page_key("https://www.youtube.com/watch?v=abc&t=10s&si=zz#x")
    assert key == page_key("https://youtube.com/watch?si=1&v=abc") == "youtube.com/watch?v=abc"
    assert page_key("https://a.com/x/?utm_source=b") == page_key("http://www.a.com/x") == "a.com/x"
    assert page_key("https://a.com/item?id=1") != page_key("https://a.com/item?id=2")


def test_programs() -> None:
    assert app_at_once("hades2.exe", "Hades II", True, WRITING) is False
    assert app_at_once("hades2.exe", "Hades II", True, ["Beat Hades II"]) is None
    for app in ("Code.exe", "WINWORD.EXE", "explorer.exe", "WindowsTerminal.exe", "Spotify.exe", "thea-desktop.exe"):
        assert app_at_once(app, "x", False, WRITING) is True
    assert app_at_once("Discord.exe", "general", False, WRITING) is None
