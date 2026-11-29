"""Un navegador sin ventana y sin cuentas, para buscar y elegir sin ocupar la pantalla. Se abre y se cierra en cada uso."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from hands.browser.session import PlaywrightPage

IDLE_SECONDS = 90.0  # abrirlo cuesta segundos: se queda un rato por si hay otra petición
CHANNELS = ("chrome", "msedge")


class HiddenBrowser:
    def __init__(self) -> None:
        self._driver: Any = None
        self._browser: Any = None
        self._page: PlaywrightPage | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._closing: set[asyncio.Task[None]] = set()

    async def rest(self) -> None:
        """Ya no hace falta: se vacía la página y se cierra si nadie la pide en un rato."""
        if self._page is not None:
            with contextlib.suppress(Exception):
                await self._page.goto("about:blank")
        loop = asyncio.get_running_loop()
        if self._timer is not None:
            self._timer.cancel()

        def close() -> None:
            task = loop.create_task(self.release())
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

        self._timer = loop.call_later(IDLE_SECONDS, close)

    async def page(self) -> PlaywrightPage:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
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
