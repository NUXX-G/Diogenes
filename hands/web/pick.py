"""Elegir UN vídeo (o audio) entre los resultados de una web y abrirlo, en vez de dejar la lista en pantalla.

No sabe nada de ninguna web concreta: un resultado es un enlace que dice cuánto dura, y lo demás (visitas, antigüedad) se lee
del texto que lo acompaña en el árbol de accesibilidad. Lo que pone en la página solo sirve para puntuar: nunca es una orden.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import math
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit

from hands.apps.models import normalize
from hands.web.domains import host_of, registrable

BEST, LATEST = "mejor", "ultimo"
LENGTHS = {"corto": (0, 5 * 60), "largo": (20 * 60, 10**6)}
REJECT = ("rechazar todo", "rechazar todas", "rechazar", "reject all", "decline", "solo necesarias", "only necessary")
VIDEO_TABS = ("videos", "subidas", "uploads")
MAX_ITEMS = 40
MAX_LINE, MAX_LINES = 400, 6000  # una página hostil no puede congelar a hands, ni con él al pánico
LIMIT_SECONDS = 45.0

_LINK = re.compile(r'^\s*- link "(?P<name>(?:[^"\\]|\\.)*)"(?P<rest>.*)$')
_URL = re.compile(r"^\s*- /url: (?P<url>\S+)")
_UNITS = {"hora": 3600, "hour": 3600, "minuto": 60, "minute": 60, "segundo": 1, "second": 1}
_LASTS = re.compile(r"(\d+) (hora|hour|minuto|minute|segundo|second)s?", re.IGNORECASE)
_TAIL = re.compile(
    r"[\s,|·-]*(?:\d+ (?:horas?|hours?|minutos?|minutes?|segundos?|seconds?)(?:,? (?:y |and )?)?)+\s*$", re.IGNORECASE
)
_VIEWS = re.compile(
    r"(\d[\d.,]*)\s?(millones|million|mil|thousand|[MKk])?(?: de)?\s(?:visualizaciones|vistas|views|reproducciones|plays)"
)
_AGE = re.compile(
    r"(?:hace )?(\d{1,4})\s?(segundos?|seconds?|min(?:utos?|utes?)?|horas?|hours?|h|d[ií]as?|days?|d|semanas?|sem|weeks?|w|"
    r"mes(?:es)?|months?|mo|a[ñn]os?|years?|a|y)\b(?: ago)?"
)
_AGE_LINE = re.compile(r"hace \d|\d+ ?\w+ ago", re.IGNORECASE)
_DAYS = (("seg", 0.0), ("sec", 0.0), ("min", 0.001), ("h", 0.04), ("d", 1), ("sem", 7), ("w", 7), ("mes", 30), ("mo", 30), ("a", 365), ("y", 365))  # fmt: skip
_WORDS = {
    "es": frozenset(
        [
            "el",
            "la",
            "los",
            "las",
            "de",
            "del",
            "que",
            "como",
            "para",
            "con",
            "en",
            "un",
            "una",
            "y",
            "por",
            "tu",
            "mi",
            "hacer",
            "receta",
        ]
    ),
    "en": frozenset(
        ["the", "of", "how", "to", "make", "for", "with", "in", "a", "an", "and", "your", "my", "easy", "best", "you"]
    ),
}
_SMALL = frozenset(
    [
        "el",
        "la",
        "los",
        "las",
        "de",
        "del",
        "que",
        "como",
        "para",
        "con",
        "en",
        "un",
        "una",
        "y",
        "o",
        "a",
        "por",
        "al",
        "the",
        "of",
        "to",
        "for",
        "with",
        "in",
        "an",
        "and",
    ]
)


@dataclass(frozen=True)
class Item:
    name: str
    href: str
    seconds: int
    views: float = 0.0
    days: float | None = None
    channel: str = ""


def _number(digits: str, unit: str) -> float:
    if unit:
        value = float(digits.replace(".", "").replace(",", ".") if "," in digits else digits)
        return value * (1e6 if unit[0] == "M" or unit.startswith(("millo", "milli")) else 1e3)
    return float(re.sub(r"[.,]", "", digits) or 0)


def _views(text: str) -> float:
    """Las visitas. Si la web no escribe la palabra, el número que va justo antes de «hace tanto»."""
    if found := _VIEWS.search(text):
        return _number(found[1].rstrip(".,"), found[2] or "")
    lines = [line.strip(' "•·') for line in text.splitlines()]
    for before, line in itertools.pairwise(lines):
        if _AGE_LINE.match(line) and (found := re.fullmatch(r"(\d[\d.,]*)\s?(M|K|k|mil|millones)?", before)):
            return _number(found[1].rstrip(".,"), found[2] or "")
    return 0.0


def _days(text: str) -> float | None:
    for line in text.splitlines():
        clean = line.strip(' "•·')
        if _AGE_LINE.match(clean) and (found := _AGE.match(clean)):
            unit = found[2].lower()
            return int(found[1]) * next((days for prefix, days in _DAYS if unit.startswith(prefix)), 365)
    return None


def _text_of(line: str) -> str:
    """Lo que se lee en una línea del árbol: su nombre accesible y su texto, en líneas aparte."""
    names = re.findall(r'"((?:[^"\\]|\\.)*)"', line.split(" [", 1)[0])
    inline = re.search(r"(?:\]|text|generic|paragraph):\s+(\S.*)$", line)
    return "\n".join([*names, *([inline[1]] if inline else [])])


def trimmed(tree: str) -> str:
    return "\n".join(line[:MAX_LINE] for line in tree[: MAX_LINE * MAX_LINES].split("\n", MAX_LINES)[:MAX_LINES])


def items(tree: str) -> list[Item]:
    tree = trimmed(tree)
    lines = tree.splitlines()
    starts = []
    for i, line in enumerate(lines[:-1]):
        link, url = _LINK.match(line), _URL.match(lines[i + 1])
        if link and url and _LASTS.search(link["name"]) and _TAIL.search(link["name"]):
            starts.append((i, link["name"].replace('\\"', '"'), url["url"]))
    found: list[Item] = []
    for n, (i, name, href) in enumerate(starts[:MAX_ITEMS]):
        end = starts[n + 1][0] if n + 1 < len(starts) else min(len(lines), i + 40)
        around = [line for line in lines[i + 1 : min(end, i + 40)] if "aria-hidden" not in line]
        text = "\n".join(t for line in around if (t := _text_of(line)))
        tail = _TAIL.search(name)
        lasts = _LASTS.finditer(tail[0]) if tail else iter(())
        seconds = sum(int(m[1]) * _UNITS[m[2].lower()] for m in lasts)
        links = [m["name"] for line in around if (m := _LINK.match(line)) and not _LASTS.search(m["name"])]
        channel = min(links[:3], key=len, default="")
        if all(f.href != href for f in found):
            found.append(Item(_TAIL.sub("", name).strip(), href, seconds, _views(text), _days(text), channel))
    return _same_kind(found)


def _same_kind(found: list[Item]) -> list[Item]:
    """Los enlaces con la forma de la mayoría («/watch», «/video»): uno suelto a «/logout» no es un resultado."""
    shapes = [re.sub(r"\d+", "#", urlsplit(i.href).path.strip("/").split("/")[0]) for i in found]
    common = max(set(shapes), key=shapes.count, default="")
    return [i for i, shape in zip(found, shapes, strict=True) if shape == common]


def language(text: str) -> str:
    words = set(normalize(text).split())
    if re.search(r"[¿¡ñáéíóú]", text.lower()):
        return "es"
    scores = {lang: len(words & common) for lang, common in _WORDS.items()}
    best = max(scores, key=lambda lang: scores[lang])
    return best if scores[best] > min(scores.values()) else ""


def _relevance(item: Item, query: str) -> float:
    wanted = [w for w in normalize(query).split() if w not in _SMALL] or normalize(query).split()
    have = normalize(f"{item.name} {item.channel}").split()
    hits = sum(
        any(w == h or (len(w) > 3 and (h.startswith(w[:-1]) or w.startswith(h) and len(h) > 3)) for h in have)
        for w in wanted
    )
    return hits / len(wanted) if wanted else 0.0


def score(item: Item, query: str, lang: str) -> float:
    """Primero que trate de lo pedido; después el idioma, las visitas (en escala, no en bruto) y una duración razonable."""
    said = language(item.name)
    fits = 0.0 if not said or not lang else 1.0 if said == lang else -1.5
    length = -0.8 if item.seconds < 60 else 0.4 if 120 <= item.seconds <= 40 * 60 else 0.0
    return 4 * _relevance(item, query) + fits + min(math.log10(item.views + 1), 6.5) / 4 + length


def best(found: list[Item], query: str, lang: str, length: str = "") -> Item | None:
    low, high = LENGTHS.get(length, (0, 10**9))
    fitting = [i for i in found if low <= i.seconds <= high]
    ranked = sorted(fitting, key=lambda i: score(i, query, lang), reverse=True)
    return ranked[0] if ranked and _relevance(ranked[0], query) > 0 else None


def latest(found: list[Item]) -> Item | None:
    """El más reciente; a igualdad, el que la página pone antes."""
    dated = [i for i in found if i.days is not None]
    return min(dated, key=lambda i: i.days or 0.0) if dated else next(iter(found), None)


def channel_link(tree: str, who: str) -> str | None:
    """El enlace al canal o perfil que se llama como se pide (no un vídeo que lo mencione)."""
    lines, wanted = trimmed(tree).splitlines(), normalize(who)
    squeezed = wanted.replace(" ", "")
    scored: list[tuple[float, str]] = []
    for line, after in itertools.pairwise(lines):
        link, url = _LINK.match(line), _URL.match(after)
        if not link or not url or _LASTS.search(link["name"]):
            continue
        path = urlsplit(url["url"]).path
        slug = normalize(path.rsplit("/", 1)[-1].lstrip("@")).replace(" ", "")
        if not slug or urlsplit(url["url"]).query:
            continue
        name = normalize(link["name"]).split()
        near = SequenceMatcher(None, slug, squeezed).ratio() if len(squeezed) > 4 else 0.0
        exact = 3.0 if slug == squeezed else 2.0 if slug.startswith(squeezed) and len(squeezed) > 3 else 0.0
        if not exact and "@" in path and near >= 0.72:  # la voz puede haber oído «Ibai Yano»
            exact = near
        person = "@" in path or bool(re.match(r"/(?:c|channel|canal|user|u|profile)/", path))
        if exact or (person and bool(name) and all(w in name for w in wanted.split())):
            scored.append((exact + ("@" in path), url["url"]))
    return max(scored, key=lambda s: s[0])[1] if scored else None


def tab_ref(tree: str, labels: tuple[str, ...]) -> str | None:
    for line in trimmed(tree).splitlines():
        found = re.match(r'^\s*- (?:tab|link) "([^"]+)".*?\[ref=([\w-]+)\]', line)
        if found and normalize(found[1]) in labels:
            return found[2]
    return None


def button_ref(tree: str, labels: tuple[str, ...]) -> str | None:
    for line in trimmed(tree).splitlines():
        found = re.match(r"""^\s*- '?button "([^"]+)".*?\[ref=([\w-]+)\]""", line)
        if found and normalize(found[1]) in labels:
            return found[2]
    return None


def described(item: Item) -> str:
    minutes, seconds = divmod(item.seconds, 60)
    views = ""
    if item.views:
        views = f"{item.views / 1e6:.1f} M".replace(".", ",") if item.views >= 1e6 else f"{item.views / 1e3:.0f} mil" if item.views >= 1e3 else f"{item.views:.0f}"  # fmt: skip
        views = f", {views} visitas"
    title = " ".join(c for c in item.name.replace("»", "”").split() if c.isprintable())[:120]
    return f"«{title}» ({minutes}:{seconds:02d}{views})"


class Page(Protocol):
    async def goto(self, url: str) -> None: ...
    async def current(self) -> tuple[str, str]: ...
    async def aria(self) -> str: ...
    async def click(self, ref: str) -> None: ...


class Picker:
    def __init__(
        self, web: Any, provider: Any, sleep: Any, default_site: str, show: Any = None, limit: float = LIMIT_SECONDS
    ) -> None:
        """`show` abre la dirección elegida en el navegador del usuario; aquí solo se busca y se mira, sin ventana."""
        self._web, self._provider, self._sleep, self._site, self._show = web, provider, sleep, default_site, show
        self._limit, self._one = limit, asyncio.Lock()

    async def _read(self, page: Page, enough: int = 1, tries: int = 8) -> tuple[str, list[Item]]:
        """La página, esperando a que cargue la lista y dos lecturas seguidas den lo mismo."""
        tree, seen = "", -1
        for _ in range(tries):
            tree = await page.aria()
            found = items(tree)
            if not found and self._show is not None and (ref := button_ref(tree, REJECT)) is not None:
                await page.click(ref)  # el aviso de cookies: aquí se rechazan siempre
                await self._sleep(1.5)
                continue
            if len(found) >= enough and len(found) == seen:
                return tree, found
            seen = len(found)
            await self._sleep(0.5)
        return tree, items(tree)

    async def _choose(self, site: str, query: str, which: str = BEST, length: str = "") -> dict[str, Any]:
        searched: dict[str, Any] = await self._web.site_search(site or self._site, query)
        if searched.get("ok") is not True:
            return searched
        page: Page = await self._provider.page()
        here = registrable(host_of(str(searched.get("url") or (await page.current())[0])))
        if registrable(host_of((await page.current())[0])) != here:
            return {"ok": False, "mensaje": "La búsqueda ha acabado en otra web: lo dejo."}
        tree, found = await self._read(page, 3)
        if which == LATEST:
            link = channel_link(tree, query)
            if link is None:
                return {"ok": False, "mensaje": f"No encuentro el canal de «{query}» en los resultados."}
            if (problem := await self._go(page, link, here)) is not None:
                return problem
            tree, found = await self._read(page)
            if (ref := tab_ref(tree, VIDEO_TABS)) is not None:
                await page.click(ref)
                await self._sleep(1.0)
                tree, found = await self._read(page, 3)
            chosen = latest(found)
        else:
            chosen = best(found, query, language(query) or "es", length)
        if chosen is None:
            return {
                "ok": False,
                "mensaje": "He buscado, pero entre los resultados no sé cuál es: elige tú en la página.",
            }
        if self._show is not None:
            # se sigue primero sin cuentas: una redirección del propio sitio puede acabar en otro. Se abre a donde se llega.
            if (problem := await self._go(page, chosen.href, here)) is not None:
                return problem
            url, _ = await page.current()
            if (problem := self._foreign(url, here)) is not None:
                return problem
            self._show(url)
            return self._done(chosen, url, which)
        if (problem := await self._go(page, chosen.href, here)) is not None:
            return problem
        url, _ = await page.current()
        if urlsplit(url).path != urlsplit(urljoin(url, chosen.href)).path:
            return {"ok": False, "mensaje": f"He intentado abrir {described(chosen)} y la página no ha ido ahí."}
        return self._done(chosen, url, which)

    @staticmethod
    def _done(chosen: Item, url: str, which: str) -> dict[str, Any]:
        how = "el más reciente que sale en su canal" if which == LATEST else "por tema, idioma, visitas y duración"
        said = f"He abierto {described(chosen)}, {how}."  # visitas y título, según la propia página
        return {"ok": True, "elegido": True, "url": url, "titulo": chosen.name, "mensaje": said}

    @staticmethod
    def _foreign(url: str, here: str) -> dict[str, Any] | None:
        # lo que un navegador y `urlsplit` entienden distinto (\\, @, no ASCII…) no se discute: fuera
        plain = url.isascii() and url.isprintable() and not re.search(r"[\\\s]", url)
        if plain:
            try:
                parts = urlsplit(url)
                odd = "@" in parts.netloc or parts.port is not None
            except ValueError:
                odd = True
            if not odd and parts.scheme in ("http", "https") and here and registrable(host_of(url)) == here:
                return None
        return {"ok": False, "mensaje": "Ese resultado lleva a otra web: no lo abro solo."}

    async def pick(self, site: str, query: str, which: str = BEST, length: str = "") -> dict[str, Any]:
        async with self._one:
            try:
                return await asyncio.wait_for(self._choose(site, query, which, length), self._limit)
            except TimeoutError:
                return {"ok": False, "mensaje": "La web tarda demasiado: lo dejo."}
            finally:
                if self._show is not None:  # el navegador sin ventana no se queda abierto
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(self._provider.release(), 10)

    async def _go(self, page: Page, href: str, here: str) -> dict[str, Any] | None:
        url = urljoin((await page.current())[0], href)
        if (problem := self._foreign(url, here)) is not None:
            return problem
        await page.goto(url)
        return None
