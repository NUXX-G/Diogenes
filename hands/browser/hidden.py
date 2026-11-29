"""Un navegador sin ventana y sin cuentas, para buscar y elegir sin ocupar la pantalla. Se abre y se cierra en cada uso."""

from __future__ import annotations

import contextlib
from typing import Any

from hands.browser.session import PlaywrightPage

CHANNELS = ("chrome", "msedge")


class HiddenBrowser:
    def __init__(self) -> None:
        self._driver: Any = None
        self._browser: Any = None
        self._page: PlaywrightPage | None = None

    async def page(self) -> PlaywrightPage:
        if self._page is None:
            from playwright.async_api import async_playwright

            self._driver = await async_playwright().start()
            try:
                for channel in CHANNELS:
                    with contextlib.suppress(Exception):
                        self._browser = await self._driver.chromium.launch(channel=channel, headless=True)
                        break
                if self._browser is None:
                    raise RuntimeError("no encuentro Chrome ni Edge")
                context = await self._browser.new_context(locale="es-ES", accept_downloads=False)
                self._page = PlaywrightPage(context, await context.new_page())
            except BaseException:
                await self.release()
                raise
        return self._page

    async def release(self) -> None:
        browser, driver = self._browser, self._driver
        self._page = self._browser = self._driver = None
        for close in (browser and browser.close, driver and driver.stop):
            if close:
                with contextlib.suppress(Exception):
                    await close()
