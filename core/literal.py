"""El trozo literal de la orden que el modelo quiere usar.

Después de leer algo de fuera, lo que sale del PC (una búsqueda, un texto, una web) no puede ser el texto del modelo: en él
caben datos escondidos (caracteres invisibles, signos, mayúsculas, letras parecidas). Estas funciones buscan en la orden del
usuario lo que el modelo quiere decir y devuelven LO QUE ESCRIBIÓ EL USUARIO, o None. El modelo solo elige qué trozo.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlsplit

from core.intent import WEB_ADDRESS
from hands.web.service import TLDS

MAX_VALUE = 500


def _plain(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", word.casefold()) if not unicodedata.combining(c))


def phrase(value: object, order: str) -> str | None:
    """Las mismas palabras, seguidas y en el mismo orden, tal como las escribió el usuario."""
    if not isinstance(value, str) or len(value) > MAX_VALUE or not order.isprintable():
        return None
    exact = value.strip()
    if exact and re.search(
        rf"(?<!\w){re.escape(exact)}(?!\w)" if exact[0].isalnum() else rf"{re.escape(exact)}(?!\w)", order
    ):
        return exact  # carácter a carácter lo que escribió, signos incluidos
    wanted = [_plain(w) for w in re.findall(r"\w+", unicodedata.normalize("NFC", value))]
    words = list(re.finditer(r"\w+", order))
    if not wanted:
        return None
    for i in range(len(words) - len(wanted) + 1):
        piece = words[i : i + len(wanted)]
        if [_plain(m.group(0)) for m in piece] == wanted:
            return order[piece[0].start() : piece[-1].end()]
    return None


def stretch(value: object, order: str) -> str | None:
    """Para buscar: si el modelo reordena o resume, el trozo de la orden que va de la primera a la última palabra que usa.
    Sigue siendo, letra a letra, lo que escribió o dijo el usuario."""
    if (exact := phrase(value, order)) is not None:
        return exact
    if not isinstance(value, str) or len(value) > MAX_VALUE or not order.isprintable():
        return None
    wanted = {w for w in (_plain(w) for w in re.findall(r"\w+", unicodedata.normalize("NFC", value))) if len(w) > 3}
    hits = [m for m in re.finditer(r"\w+", order) if _plain(m.group(0)) in wanted]
    return order[hits[0].start() : hits[-1].end()] if hits else None


def _host(address: str) -> str | None:
    """El host si es solo ASCII y sin nada raro (usuario, puerto); None si no."""
    if not address.isascii() or re.search(r"[\s\\@]", address):
        return None
    try:
        parts = urlsplit(address if "://" in address else f"https://{address}")
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return None
    fine = parts.scheme in ("http", "https") and port is None
    return host if fine and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host) else None


def _written(order: str) -> list[tuple[str, str]]:
    """(lo escrito, su host) de cada dirección de la orden."""
    found = [
        m.group(0).rstrip(".,;:!?)»\"'") for m in WEB_ADDRESS.finditer(order) if order[m.start() - 1 : m.start()] != "@"
    ]
    return [(text, host) for text in found if (host := _host(text)) is not None]


def _bare(host: str) -> str:
    return host.removeprefix("www.")


def _front(address: str) -> bool:
    parts = urlsplit(address if "://" in address else f"https://{address}")
    return parts.path in ("", "/") and not parts.query and not parts.fragment


def _address(value: str, order: str) -> str | None:
    """La dirección escrita en la orden que es la del modelo: la misma, o la única de ese host si el modelo da su portada."""
    host = _host(value)
    if host is None:
        return None
    written = _written(order)
    for text, _said in written:
        if value in (text, f"https://{text}", text.removeprefix("https://")):
            return text
    same = [text for text, said in written if _bare(said) == _bare(host)]
    return same[0] if len(same) == 1 and _front(value) and _front(same[0]) else None


def _labels(order: str) -> set[str]:
    hosts = (_host(m.group(0).rstrip(".,;:!?)»")) for m in WEB_ADDRESS.finditer(order))  # también los de un correo
    return {_bare(host).partition(".")[0] for host in hosts if host is not None}


def site(value: object, order: str) -> str | None:
    """Un sitio para buscar: la dirección que escribió el usuario o el nombre que dijo, nunca otro que se le parezca."""
    if not isinstance(value, str) or not value.isascii():
        return None
    if _host(value) is not None:
        return _address(value, order)
    plain = re.fullmatch(r"[A-Za-z0-9 ]+", value) and _plain(value.strip()) not in _labels(order)
    return phrase(value, order) if plain else None


def url(value: object, order: str) -> str | None:
    """Una web para abrir: la dirección escrita por el usuario, o la portada del sitio que nombra."""
    host = _host(value) if isinstance(value, str) else None
    if host is None or not isinstance(value, str):
        return None
    if (text := _address(value, order)) is not None:
        return text if "://" in text else f"https://{text}"
    label, _, ending = _bare(host).partition(".")
    named = ending in TLDS and re.fullmatch(r"[a-z0-9]{3,}", label) and label not in _labels(order)
    if not named or not _front(value) or (name := phrase(label, order)) is None or not name.isascii():
        return None
    return f"https://www.{name.lower()}.{ending}/"
