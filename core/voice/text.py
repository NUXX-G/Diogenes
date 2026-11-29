"""Texto que entra y sale por la voz, sin nada de audio (se prueba sin micrófono)."""

from __future__ import annotations

import re

from hands.apps.models import normalize

MAX_SPOKEN = 400
YES = frozenset(
    [
        "si",
        "si claro",
        "si por favor",
        "si hazlo",
        "hazlo",
        "confirmo",
        "confirmado",
        "adelante",
        "vale",
        "yes",
        "do it",
    ]
)
NO = frozenset(["no", "no no", "no lo hagas", "cancela", "cancelar", "dejalo", "mejor no", "nope"])
STOP = frozenset(["para", "parate", "stop", "callate", "calla", "parar"])
# Lo que suele entender el reconocedor cuando oye «Diógenes»
_WAKE = re.compile(r"^\W*(?:(?:oye|hey|eh|ok)\W+)?d[ií][oó]?[gj][eé]n[eé]s?\b\W*", re.IGNORECASE)


def after_wake_word(text: str) -> str:
    """«Oye Diógenes, abre Spotify» → «abre Spotify»; '' si no empieza llamándole."""
    found = _WAKE.match(text)
    return text[found.end() :].strip() if found else ""


def speakable(text: str) -> str:
    """Lo que se dice en voz alta: sin marcas, direcciones ni avisos entre paréntesis, y corto."""
    text = re.sub(r"\(Aviso:.*?\)\s*$", "", text, flags=re.DOTALL)
    text = re.sub(r"https?://\S+", "un enlace", text)
    text = re.sub(r"[*_`#«»|→⚠⏰✓✗]", "", text)
    text = " ".join(text.split())
    if len(text) <= MAX_SPOKEN:
        return text
    cut = text.rfind(". ", 0, MAX_SPOKEN)
    return text[: cut + 1] if cut > 0 else text[:MAX_SPOKEN].rsplit(" ", 1)[0] + "."


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?…:])\s+", text) if re.search(r"\w", s)]


def yes_or_no(text: str) -> bool | None:
    words = normalize(text)
    return True if words in YES else False if words in NO else None


def is_stop(text: str) -> bool:
    return normalize(text) in STOP
