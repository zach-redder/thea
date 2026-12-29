"""Browser channel: the extension in apps/browser, one for each browser that's open (docs/focus.md)."""

from __future__ import annotations

import asyncio
import logging
from typing import Protocol

from thea_contracts import BrowserFocus, ToBrowser

logger = logging.getLogger(__name__)


class Browser(Protocol):
    async def send(self, message: ToBrowser) -> None: ...


class BrowserLink:
    def __init__(self) -> None:
        self._browsers: list[Browser] = []
        self.told = BrowserFocus(on=False)

    @property
    def connected(self) -> bool:
        return bool(self._browsers)

    def attach(self, browser: Browser) -> None:
        self._browsers.append(browser)

    def used(self, browser: Browser) -> None:
        """The one he's in, or was last."""
        self.detach(browser)
        self.attach(browser)

    def detach(self, browser: Browser) -> None:
        if browser in self._browsers:
            self._browsers.remove(browser)

    async def tell(self, focus: BrowserFocus) -> bool:
        """False if they know that already."""
        if focus.says(self.told):
            return False
        self.told = focus
        await self.send(focus)
        return True

    async def send(self, message: ToBrowser) -> None:
        """To all of them: tabs have numbers of their own in each, so a cover also says which page it's for."""
        await asyncio.gather(*(self._send(b, message) for b in list(self._browsers)))

    async def send_one(self, message: ToBrowser) -> None:
        """Only to the one he used last."""
        if self._browsers:
            await self._send(self._browsers[-1], message)

    async def _send(self, browser: Browser, message: ToBrowser) -> None:
        try:
            await browser.send(message)
        except Exception as err:  # it closed between two messages
            logger.warning("couldn't reach a browser (%s)", type(err).__name__)
            self.detach(browser)
