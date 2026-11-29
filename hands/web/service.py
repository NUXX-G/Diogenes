"""web.open y web.site_search: abrir una URL y buscar dentro de cualquier web, descubriendo cómo busca.

Orden de estrategias (la más barata primero): 1) plantilla ya aprendida, 2) descriptor OpenSearch de la web,
3) automatización con el navegador de Diogenes (browser.*). La plantilla que funciona se guarda en SQLite.
"""

from __future__ import annotations

import logging
import re
import webbrowser
from collections.abc import Callable, Sequence
from typing import Any
from urllib.parse import quote_plus, urlsplit

import httpx

from hands.apps.models import normalize
from hands.browser.service import BrowserService, BrowserUnavailable
from hands.web.fetch import Fetcher, FetchResult
from hands.web.opensearch import PLACEHOLDER
from hands.web.store import TemplateStore
from hands.web.strategies import BrowserSearchStrategy, OpenSearchStrategy, SearchStrategy

Opener = Callable[[str], None]

log = logging.getLogger("hands.web")
DIOGENES_BROWSER = "navegador de Diogenes"
SYSTEM_BROWSER = "navegador del sistema"
STRATEGY_LABELS = {"aprendida": "plantilla aprendida", "opensearch": "OpenSearch", "navegador": "navegador"}

# Para un nombre sin dominio ("youtube") se prueban dominios habituales; no hay ninguna web escrita a mano.
TLDS = ("com", "es", "org", "net", "tv", "io")


def _is_http_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in {"http", "https"} and bool(parts.hostname)


def _same_site(url_a: str, url_b: str) -> bool:
    """Mismo sitio = mismos dos últimos rótulos del host (suficiente para descartar dominios ajenos)."""
    a, b = urlsplit(url_a).hostname or "", urlsplit(url_b).hostname or ""
    return bool(a) and a.split(".")[-2:] == b.split(".")[-2:]


def _with_warning(result: dict[str, Any], warning: str | None) -> dict[str, Any]:
    """Si se abrió en el navegador del sistema por un fallo, el resultado lo dice y no se promete seguir con browser.*."""
    if warning is None:
        return result
    result["aviso"] = warning
    result["mensaje"] += (
        f". AVISO: {warning}. Lo he abierto en el navegador del sistema; desde ahí no puedo seguir con browser_*."
    )
    result.pop("siguiente", None)
    return result


def open_in_browser(url: str) -> None:
    webbrowser.open(url)


def _candidates(site: str) -> list[str]:
    """URLs a probar para llegar a la portada de `site`: una URL o dominio dado, o `www.<nombre>.<tld>`."""
    site = site.strip()
    if _is_http_url(site):
        return [site]
    if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/.*)?", site):
        return [f"https://{site}"]
    slug = normalize(site).replace(" ", "")
    return [f"https://www.{slug}.{tld}" for tld in TLDS] if slug else []


def _site_key(site: str) -> str:
    site = site.strip().lower()
    if _is_http_url(site) or "." in site:
        host = urlsplit(site if "://" in site else f"//{site}").hostname or site
        return host.removeprefix("www.")
    return normalize(site)


class WebService:
    def __init__(
        self,
        store: TemplateStore,
        fetch: Fetcher,
        opener: Opener = open_in_browser,
        strategies: Sequence[SearchStrategy] | None = None,
        browser: BrowserService | None = None,
        own_browser: bool = False,
    ) -> None:
        self._own = own_browser  # abrir una web va al navegador del usuario, con sus cuentas
        self._store = store
        self._fetch = fetch
        self._open = opener
        self._browser = browser
        self._seen: dict[
            str, Any
        ] = {}  # la página que dejó abierta la última llamada a _show, si fue en nuestro Chrome
        self._strategies: list[SearchStrategy] = (
            list(strategies)
            if strategies is not None
            else [
                OpenSearchStrategy(fetch),
                BrowserSearchStrategy(),
            ]
        )

    async def _show(self, url: str) -> tuple[str, str | None]:
        """Abre la URL en el Chrome de Diogenes (para poder seguir con browser.*) y, si no se puede, en el del sistema.

        Devuelve dónde y, si hubo que recurrir al del sistema por un fallo, el motivo: nunca se cae en silencio."""
        reason = None
        self._seen = {}
        if self._browser is not None:
            try:
                result = await self._browser.open(url)
                if result.get("ok"):
                    if isinstance(result.get("pagina"), str):
                        self._seen = {"titulo": result.get("titulo", ""), "pagina": result["pagina"]}
                    return DIOGENES_BROWSER, None
                reason = str(result.get("mensaje") or "no se pudo abrir la página")
            except Exception as exc:
                log.warning("no se pudo usar el navegador de Diogenes; se usa el del sistema", exc_info=True)
                reason = f"{BrowserUnavailable.PREFIX}{type(exc).__name__}: {exc}"
        self._open(url)
        return SYSTEM_BROWSER, reason

    async def open(self, url: str) -> dict[str, Any]:
        if not _is_http_url(url):
            return {"ok": False, "mensaje": "Solo se abren URLs http o https."}
        if self._own:
            self._open(url)
            return {"ok": True, "mensaje": f"Abierto {url} en tu navegador", "abierto_en": SYSTEM_BROWSER}
        where, warning = await self._show(url)
        result = {"ok": True, "mensaje": f"Abierto {url} en el {where}", "url": url, "abierto_en": where}
        return _with_warning({**result, **self._seen}, warning)

    def _found(self, site: str, url: str, origin: str, shown: tuple[str, str | None]) -> dict[str, Any]:
        where, warning = shown
        label = STRATEGY_LABELS.get(origin, origin)
        result = {
            "ok": True,
            "mensaje": f"Resultados de {site} abiertos en el {where} (estrategia: {label})",
            "url": url,
            "origen": origin,
            "estrategia": label,
            "abierto_en": where,
            "siguiente": (
                "Si la petición era solo buscar, has terminado. Si pedía algo más (abrir un resultado concreto, "
                "ordenar, leer un dato), la página ya está abierta y va aquí abajo: sigue con browser_click sin "
                "pedir otro snapshot."
                if self._seen
                else "Si la petición era solo buscar, has terminado. Si pedía algo más (abrir un resultado concreto, "
                "ordenar, leer un dato), la página ya está abierta: sigue con browser_snapshot y browser_click."
            ),
        }
        return _with_warning({**result, **self._seen}, warning)

    async def site_search(self, site: str, query: str) -> dict[str, Any]:
        key = _site_key(site)
        if not key or not query.strip():
            return {"ok": False, "mensaje": "Faltan el sitio o la consulta."}

        learned = self._store.get(key)
        if learned is not None:
            url = self._build_url(learned.template, query)
            shown = await self._show(url)
            self._store.record_success(key)
            return self._found(site, url, "aprendida", shown)

        page = await self._home(site)
        by_browser_only = False
        candidates = _candidates(site)
        if page is None and len(candidates) == 1 and any(self._browser_verified(s) for s in self._strategies):
            # la descarga HTTP falla (a menudo, protección anti-bots) pero el dominio es explícito: que lo intente el navegador
            page, by_browser_only = FetchResult(candidates[0], 0, ""), True
        if page is None:
            return {"ok": False, "mensaje": f"No he podido abrir la web '{site}'. ¿Puedes darme el dominio exacto?"}

        intentadas = []
        for strategy in self._strategies:
            if by_browser_only and not self._browser_verified(strategy):
                continue
            intentadas.append(strategy.name)
            template = await strategy.discover(page, query)
            if template is None or not _same_site(template, page.url):
                continue
            url = self._build_url(template, query)
            if not self._browser_verified(strategy) and not await self._works(url):
                continue
            self._store.save(key, page.url, template, strategy.name)
            return self._found(site, url, strategy.name, await self._show(url))

        return {
            "ok": False,
            "mensaje": f"No he descubierto cómo se busca en {site} (probado: {', '.join(intentadas)}). "
            "Si la web está abierta en el navegador de Diogenes, puedes pedirme que use su buscador paso a paso.",
        }

    @staticmethod
    def _browser_verified(strategy: SearchStrategy) -> bool:
        """El navegador ya cargó de verdad la página de resultados: repetirlo por HTTP solo añade falsos fallos."""
        return bool(getattr(strategy, "verified_by_browser", False))

    @staticmethod
    def _build_url(template: str, query: str) -> str:
        return template.replace(PLACEHOLDER, quote_plus(query))

    async def _home(self, site: str) -> FetchResult | None:
        for url in _candidates(site):
            try:
                page = await self._fetch(url)
            except httpx.HTTPError:
                continue
            if page.status < 400:
                return page
        return None

    async def _works(self, url: str) -> bool:
        """Verificación barata: la URL de resultados responde. La comprobación de título/URL llega con el navegador."""
        try:
            return (await self._fetch(url)).status < 400
        except httpx.HTTPError:
            return False
