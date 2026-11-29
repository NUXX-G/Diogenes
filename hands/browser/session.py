"""Lanza o se conecta a un Chrome/Edge con perfil dedicado de Diogenes (nunca el perfil personal) por CDP.

La depuración remota va solo en 127.0.0.1. El perfil vive en `data/browser-profile` (ignorado por Git).
Código específico de Windows: los tests usan un navegador falso (ver tests/test_browser.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core import privacy
from hands.browser.service import BrowserUnavailable, ClickIntercepted

DEFAULT_PORT = 9222
DEFAULT_PROFILE = Path("data/browser-profile")
RELEASE_TIMEOUT_SECONDS = 3.0
_CANDIDATES = {
    "chrome": [r"%ProgramFiles%\Google\Chrome\Application\chrome.exe", r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe", r"%LocalAppData%\Google\Chrome\Application\chrome.exe"],
    "edge": [r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe", r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"],
}  # fmt: skip


def find_browser(preferred: str = "chrome") -> Path | None:
    order = [preferred, *(k for k in _CANDIDATES if k != preferred)]
    for kind in order:
        for template in _CANDIDATES.get(kind, []):
            path = Path(os.path.expandvars(template))
            if path.is_file():
                return path
    return None


def launch_args(executable: Path, profile: Path, port: int) -> list[str]:
    """Perfil propio + depuración remota solo en loopback. Sin `--remote-allow-origins=*`."""
    return [
        str(executable),
        f"--remote-debugging-port={port}",
        "--remote-debugging-address=127.0.0.1",
        f"--user-data-dir={profile.resolve()}",
        "--no-first-run",
        *privacy.CHROME,
        "--no-default-browser-check",
    ]


class PlaywrightPage:
    """Adaptador de una pestaña de Playwright a `BrowserPage`. Sigue a la pestaña más reciente (clics que abren otra)."""

    def __init__(self, context: BrowserContext, page: Page) -> None:
        self._context = context
        self._page = page
        context.on("page", self._adopt)

    def _adopt(self, page: Page) -> None:
        self._page = page

    async def _live(self) -> Page:
        if self._page.is_closed():
            pages = self._context.pages
            self._page = pages[-1] if pages else await self._context.new_page()
        return self._page

    async def goto(self, url: str) -> None:
        page = await self._live()
        await page.goto(url, wait_until="domcontentloaded", timeout=20_000)

    async def current(self) -> tuple[str, str]:
        page = await self._live()
        return page.url, await page.title()

    async def aria(self) -> str:
        page = await self._live()
        await page.wait_for_load_state("domcontentloaded")
        return await page.locator("body").aria_snapshot(mode="ai", timeout=8_000)

    async def click(self, ref: str) -> None:
        page = await self._live()
        try:
            await page.locator(f"aria-ref={ref}").click(timeout=5_000)
        except PlaywrightTimeoutError as exc:
            if "intercepts pointer events" in str(exc):
                raise ClickIntercepted(ref) from exc
            raise
        await self._settle(loaded=True)

    async def fill(self, ref: str, text: str, enter: bool) -> None:
        page = await self._live()
        target = page.locator(f"aria-ref={ref}")
        await target.fill(text, timeout=5_000)
        if enter:
            await target.press("Enter")
        await self._settle()

    async def is_sensitive(self, ref: str) -> bool:
        page = await self._live()
        script = (
            "e => e.type === 'password' || /^cc-|one-time-code/.test(e.autocomplete || '')"
            " || /card|cvv|cvc|iban/i.test((e.name || '') + (e.id || ''))"
        )
        try:
            return bool(await page.locator(f"aria-ref={ref}").evaluate(script, timeout=3_000))
        except Exception:  # noqa: BLE001
            return True  # ante la duda, no se escribe

    async def is_multiline(self, ref: str) -> bool:
        page = await self._live()
        script = "e => e.tagName === 'TEXTAREA' || e.isContentEditable"
        try:
            return bool(await page.locator(f"aria-ref={ref}").evaluate(script, timeout=3_000))
        except Exception:  # noqa: BLE001
            return False

    async def href(self, ref: str) -> str:
        """Destino absoluto del enlace que contiene al elemento, leído del DOM en este momento."""
        page = await self._live()
        script = "e => { const a = e.closest('a[href]'); return a ? a.href : ''; }"
        return str(await page.locator(f"aria-ref={ref}").evaluate(script, timeout=3_000))

    async def back(self) -> None:
        page = await self._live()
        await page.go_back(wait_until="domcontentloaded", timeout=10_000)

    async def _settle(self, *, loaded: bool = False) -> None:
        """Espera a que la página esté lista para leerla. Tras un clic, además, a que cargue y a que el título deje de
        ser el genérico del sitio («YouTube»): si no, se comprobaría el nombre del vídeo contra una página a medias."""
        page = await self._live()
        with contextlib.suppress(Exception):
            await page.wait_for_load_state("load" if loaded else "domcontentloaded", timeout=5_000)
        await asyncio.sleep(0.4)
        if not loaded:
            return
        host = (urlsplit(page.url).hostname or "").removeprefix("www.").split(".")[0]
        for _ in range(12):  # como mucho ~3 s más
            with contextlib.suppress(Exception):
                title = (await page.title()).strip().lower()
                if title and title != host:
                    return
            await asyncio.sleep(0.25)


def driver_problem() -> str | None:
    """Por qué no puede arrancar el driver de Playwright (un `node.exe` dentro del paquete), o None si parece estar bien."""
    try:
        from playwright._impl._driver import compute_driver_executable

        node = Path(compute_driver_executable()[0])
    except Exception as exc:  # noqa: BLE001
        return f"no encuentro el driver de Playwright ({type(exc).__name__}: {exc})"
    if not node.is_file():
        return f"falta {node}: el entorno de Python está incompleto; reinstálalo con uv sync"
    return None


def explain_start_failure(exc: BaseException) -> str:
    """Motivo legible de que `async_playwright().start()` fallase: driver ausente, bloqueado por la política u otro."""
    if missing := driver_problem():
        return missing
    if isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in {5, 1260, 4551}:
        return f"Windows no deja ejecutar el driver de Playwright (¿política de control de aplicaciones?): {exc}"
    if isinstance(exc, FileNotFoundError):
        return (
            "no puedo lanzar el driver de Playwright aunque el archivo existe (¿lo bloquea la política de control "
            f"de aplicaciones del centro o un antivirus?): {exc}"
        )
    return f"Playwright no arranca ({type(exc).__name__}: {exc})"


class BrowserSession:
    def __init__(self, preferred: str = "chrome", profile: Path = DEFAULT_PROFILE, port: int = DEFAULT_PORT) -> None:
        self._preferred = preferred
        self._profile = profile
        self._port = port
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._page: PlaywrightPage | None = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._lock = asyncio.Lock()

    @property
    def pid(self) -> int | None:
        """PID del navegador que lanzó Diogenes, si sigue abierto (si no lo lanzó él, no es suyo y no se protege)."""
        return self._proc.pid if self._proc is not None and self._proc.poll() is None else None

    @property
    def _endpoint(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    async def page(self) -> PlaywrightPage:
        async with self._lock:
            if self._page is not None and self._browser is not None and self._browser.is_connected():
                return self._page
            try:
                return await self._connect()
            except BrowserUnavailable:
                raise
            except (OSError, RuntimeError, PlaywrightError) as exc:
                raise BrowserUnavailable(f"{type(exc).__name__}: {exc}") from exc

    async def _connect(self) -> PlaywrightPage:
        if self._pw is None:
            try:
                self._pw = await async_playwright().start()
            except Exception as exc:
                raise BrowserUnavailable(explain_start_failure(exc)) from exc
        if not await self._alive():
            self._start()
            await self._wait_alive()
        self._browser = await self._pw.chromium.connect_over_cdp(self._endpoint)
        context = self._browser.contexts[0] if self._browser.contexts else await self._browser.new_context()
        page = context.pages[0] if context.pages else await context.new_page()
        self._page = PlaywrightPage(context, page)
        return self._page

    async def _alive(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=1.0, trust_env=False) as client:
                return (await client.get(f"{self._endpoint}/json/version")).status_code == 200
        except httpx.HTTPError:
            return False

    def _start(self) -> None:
        if sys.platform != "win32":
            raise BrowserUnavailable("lanzarlo solo está soportado en Windows; conecta uno ya abierto por CDP")
        executable = find_browser(self._preferred)
        if executable is None:
            raise BrowserUnavailable("no encuentro Chrome ni Edge instalados")
        self._profile.mkdir(parents=True, exist_ok=True)
        try:
            self._proc = subprocess.Popen(launch_args(executable, self._profile, self._port))
        except OSError as exc:
            raise BrowserUnavailable(
                f"no he podido lanzar {executable} ({exc}); ¿lo bloquea la política del centro?"
            ) from exc

    async def _wait_alive(self, timeout: float = 15.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if await self._alive():
                return
            await asyncio.sleep(0.3)
        raise BrowserUnavailable("el navegador no abrió el puerto de depuración a tiempo")

    async def release(self) -> None:
        """Corta la conexión de Playwright sin cerrar ventanas; la siguiente acción vuelve a conectarse.

        No toma `_lock`: tiene que funcionar aunque otra llamada lleve segundos esperando al navegador. Parar Playwright
        interrumpe además cualquier orden que siguiera en vuelo. El navegador es un proceso aparte y sigue abierto.
        """
        playwright, self._pw = self._pw, None
        self._browser = None
        self._page = None
        if playwright is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(playwright.stop(), RELEASE_TIMEOUT_SECONDS)

    async def aclose(self) -> None:
        if self._pw is not None:
            await self._pw.stop()  # desconecta; el navegador sigue abierto para el usuario
