"""Reading the page he has open, through the extension."""

import asyncio

import pytest

from thea_agent.channels.browser import BrowserLink
from thea_agent.focus.relevance import may_read
from thea_contracts import BrowserRead, BrowserText, ToBrowser


class Tab:
    def __init__(self, link: BrowserLink, url: str = "", text: str = "") -> None:
        self.link, self.url, self.text = link, url, text

    async def send(self, message: ToBrowser) -> None:
        if isinstance(message, BrowserRead):
            answer = BrowserText(asked=message.id, url=self.url, title="T", text=self.text)
            asyncio.get_running_loop().call_soon(self.link.answered, answer)


async def test_the_browser_he_is_in_answers() -> None:
    link = BrowserLink()
    link.attach(Tab(link))
    link.attach(Tab(link, "https://example.com/hamlet", "Hamlet hesitates."))
    page = await link.read()
    assert page is not None and page.text == "Hamlet hesitates."


async def test_no_browser_in_front_or_none_at_all() -> None:
    link = BrowserLink()
    assert await link.read() is None
    link.attach(Tab(link))
    assert await link.read(limit_s=0.05) is None


async def test_an_answer_nobody_waits_for_is_dropped() -> None:
    link = BrowserLink()
    link.answered(BrowserText(asked=BrowserRead().id, url="https://a.example", title="", text="x"))


async def test_a_private_page_is_never_handed_on() -> None:
    link = BrowserLink()
    link.attach(Tab(link, "https://accounts.example.com/login", "Password"))
    assert await link.read(limit_s=0.05) is None


@pytest.mark.parametrize(
    ("url", "title", "fine"),
    [
        ("https://en.wikipedia.org/wiki/Hamlet", "Hamlet", True),
        ("https://en.wikipedia.org/wiki/Riverbank", "Riverbank", True),
        ("https://github.com/login", "Sign in to GitHub", False),
        ("https://www.firstbank.example/accounts", "First Bank - Accounts", False),
        ("https://www.paypal.com/summary", "Summary", False),
        ("https://mychart.example.org/home", "Home", False),
        ("https://shop.example.com/checkout/pay", "Your order", False),
        ("http://localhost:3000/", "THEA", False),
        ("chrome://settings", "Settings", False),
    ],
)
def test_which_pages_she_may_read(url: str, title: str, fine: bool) -> None:
    assert may_read(url, title) is fine
