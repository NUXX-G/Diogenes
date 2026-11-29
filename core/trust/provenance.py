"""Procedencia: de dónde sale cada valor. Lo externo se maneja por referencia opaca (`@correo1`).

Un argumento que usa una referencia hereda su procedencia. Uno que escribe el modelo es del usuario solo si el modelo no
ha podido ver contenido externo en esta conversación, o si el usuario lo escribió tal cual.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Source(StrEnum):
    USER = "usuario"
    EXTERNAL = "externo"


@dataclass(frozen=True)
class Datum:
    ref: str
    kind: str
    value: Any
    source: Source


# El tipo aparece en la referencia, que el modelo ve: lista cerrada, para que nadie esconda texto en él.
KINDS = frozenset(
    {"correo", "evento", "contacto", "archivo", "documento", "pagina", "pantalla", "mensaje", "notificacion", "ubicacion",
     "imagen", "fecha_hora", "fecha", "numero", "si_no", "email", "url", "texto", "resumen", "nota", "salida"}
)  # fmt: skip
REF = re.compile(r"(?<![\w.@])@([a-z_]{1,24}\d{1,9})(?![\w@]|\.\w)")
MAX_DATA = 500


def worst(sources: Iterable[Source]) -> Source:
    return Source.EXTERNAL if any(s is not Source.USER for s in sources) else Source.USER


class DataStore:
    def __init__(self) -> None:
        self._data: dict[str, Datum] = {}
        self._count = 0

    def put(self, kind: str, value: Any, *, source: Source = Source.EXTERNAL) -> Datum:
        known = kind if kind in KINDS else "dato"
        self._count += 1
        datum = Datum(f"@{known}{self._count}", known, value, source)
        self._data[datum.ref] = datum
        if len(self._data) > MAX_DATA:
            del self._data[next(iter(self._data))]
        return datum

    def get(self, ref: str) -> Datum | None:
        return self._data.get(ref)

    def clear(self) -> None:
        self._data.clear()

    def resolve(self, value: Any) -> tuple[Any, Source]:
        """El valor con las referencias puestas, y EXTERNAL si ha intervenido algo externo o inventado."""
        if isinstance(value, str):
            whole = value.strip()
            if REF.fullmatch(whole):
                datum = self.get(whole)
                return (value, Source.EXTERNAL) if datum is None else (datum.value, datum.source)
            used = [self.get(m.group(0)) for m in REF.finditer(value)]
            return self.expand(value), worst(d.source for d in used if d is not None)
        if isinstance(value, (list, tuple)):
            pairs = [self.resolve(v) for v in value]
            return [v for v, _ in pairs], worst(s for _, s in pairs)
        if isinstance(value, dict):
            keys = [self.resolve(k) for k in value]
            items = [self.resolve(v) for v in value.values()]
            resolved = dict(zip((str(k) for k, _ in keys), (v for v, _ in items), strict=True))
            return resolved, worst(s for _, s in [*keys, *items])
        return value, Source.USER

    def expand(self, text: str, render: Callable[[Any], str] = str) -> str:
        """Para enseñárselo al usuario (nunca al modelo)."""
        return REF.sub(lambda m: render(d.value) if (d := self.get(m.group(0))) else m.group(0), text)


def _words(text: str) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", plain))


_EXACT = re.compile(r"[@/\\:.]")


def said_by_user(value: Any, orders: Iterable[str]) -> bool:
    """¿Está ese valor, tal cual, en lo que el usuario ha escrito?"""
    if value is None or isinstance(value, (bool, int, float)):
        return True
    if isinstance(value, (list, tuple)):
        return all(said_by_user(v, orders) for v in value)
    if isinstance(value, dict):
        return all(said_by_user(v, orders) for v in value.values())
    text = str(value).strip()
    if not text:
        return True
    if _EXACT.search(text):
        # Direcciones, rutas y URL: carácter a carácter, y que no sean un trozo de otra cosa más larga
        exact = re.compile(rf"(?<![\w@./\\:-]){re.escape(text)}(?![\w@/\\-]|[.:]\w)", re.IGNORECASE)
        return any(exact.search(order) for order in orders)
    words = _words(text)
    return bool(words) and any(f" {words} " in f" {_words(order)} " for order in orders)


class Taint:
    """¿Ha entrado contenido externo en lo que ve el planificador? Una vez que entra, no se va hasta `clear`."""

    def __init__(self) -> None:
        self._sources: set[str] = set()
        self._orders: list[str] = []

    def order(self, text: str) -> None:
        self._orders = [*self._orders[-19:], text]

    def saw(self, tool: str) -> None:
        self._sources.add(tool)

    @property
    def tainted(self) -> bool:
        return self._is_tainted()

    def _is_tainted(self) -> bool:
        return bool(self._sources)

    def of(self, value: Any, resolved: Source) -> Source:
        if resolved is not Source.USER:
            return Source.EXTERNAL
        if not self.tainted or said_by_user(value, self._orders):
            return Source.USER
        return Source.EXTERNAL

    def clear(self) -> None:
        self._sources.clear()
        self._orders.clear()
